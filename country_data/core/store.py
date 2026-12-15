"""Parquet store for country time series.

Layout under the data root:
  curated/series.parquet                 one row per series: metadata + latest quality record
  curated/obs/<layer>/<code>.parquet     observations (code, date, value), one file per series
  manifests/<run_id>.json                what a fetch run did, per series

The (code, date, value) shape matches the Scraper lake's macro.series_daily table, so these
files can be loaded there later without reshaping.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

# Kinds whose values must be strictly positive; anything else (yields, spreads) may be <= 0.
POSITIVE_KINDS = {"price_index", "total_return_index", "etf_total_return", "etf_price", "fx_rate", "commodity_price"}


@dataclass(frozen=True)
class Series:
    code: str          # our id, e.g. USA.IDX.SPX
    country_iso3: str  # WLD for global series such as commodities
    layer: str
    name: str
    source: str        # fetcher name, e.g. yahoo
    source_code: str   # the source's own id, e.g. ^GSPC
    unit: str
    currency: str
    freq: str          # D, M, Q or Y
    kind: str          # price_index | total_return_index | fx_rate | commodity_price | rate_pct | spread_bp ...
    licence: str


def clean(values: pd.Series) -> pd.Series:
    """Index -> tz-naive calendar dates (exchange-local), sorted, unique (last wins), no NaN."""
    s = pd.Series(values, dtype="float64").dropna()
    idx = pd.DatetimeIndex(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)  # keep exchange-local wall time, so the date is the trading date
    s.index = idx.normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.index.name = "date"
    return s


def quality(s: Series, values: pd.Series, today: date | None = None) -> dict:
    today = today or date.today()
    if values.empty:
        return {"n_obs": 0, "first_date": None, "last_date": None, "non_positive": 0,
                "max_gap_days": None, "stale_days": None}
    gaps = values.index.to_series().diff().dt.days.dropna()
    last = values.index[-1].date()
    return {
        "n_obs": int(len(values)),
        "first_date": values.index[0].date().isoformat(),
        "last_date": last.isoformat(),
        "non_positive": int((values <= 0).sum()) if s.kind in POSITIVE_KINDS else 0,
        "max_gap_days": int(gaps.max()) if len(gaps) else 0,
        "stale_days": (today - last).days,
    }


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.meta_path = self.root / "curated" / "series.parquet"

    def obs_path(self, s: Series) -> Path:
        return self.root / "curated" / "obs" / s.layer / f"{s.code}.parquet"

    def read(self, s: Series) -> pd.Series:
        p = self.obs_path(s)
        if not p.exists():
            return pd.Series(dtype="float64", name="value")
        df = pd.read_parquet(p)
        return pd.Series(df["value"].to_numpy(), index=pd.DatetimeIndex(df["date"], name="date"), name="value")

    def write(self, s: Series, values: pd.Series, retrieved_at: str) -> dict:
        """Merge new values over stored ones (new wins on overlapping dates), count revisions."""
        new = clean(values)
        old = self.read(s)
        common = old.index.intersection(new.index)
        revised = int((~np.isclose(old[common].to_numpy(), new[common].to_numpy(), rtol=1e-9, atol=0)).sum())
        merged = new.combine_first(old).sort_index() if len(old) else new
        df = merged.rename("value").reset_index()
        df.insert(0, "code", s.code)
        p = self.obs_path(s)
        p.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(p, index=False)
        q = quality(s, merged)
        q.update(new_rows=int(len(merged) - len(old)), revised_values=revised)
        self._upsert_meta(s, q, retrieved_at)
        return q

    @property
    def meta_dir(self) -> Path:
        return self.root / "curated" / "meta"

    def _upsert_meta(self, s: Series, q: dict, retrieved_at: str) -> None:
        """One JSON file per series, so parallel scraper processes never overwrite each other's metadata."""
        row = {**asdict(s), **{k: q[k] for k in ("n_obs", "first_date", "last_date", "non_positive",
                                                 "max_gap_days")}, "retrieved_at": retrieved_at}
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.meta_dir / f".{s.code}.json.tmp"
        tmp.write_text(json.dumps(row, default=str))
        tmp.replace(self.meta_dir / f"{s.code}.json")  # atomic rename

    def series_table(self) -> pd.DataFrame:
        if self.meta_dir.exists():
            rows = [json.loads(p.read_text()) for p in sorted(self.meta_dir.glob("*.json"))]
            if rows:
                return pd.DataFrame(rows).sort_values(["layer", "country_iso3", "code"]).reset_index(drop=True)
        if self.meta_path.exists():  # store written before per-series metadata existed
            return pd.read_parquet(self.meta_path)
        return pd.DataFrame()

    def consolidate(self) -> Path:
        """Snapshot all metadata into series.parquet (handy for pandas/Excel); the JSON files stay the source."""
        t = self.series_table()
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        t.to_parquet(self.meta_path, index=False)
        return self.meta_path

    def migrate_meta(self) -> int:
        """Split a legacy series.parquet into per-series JSON files (one-time)."""
        if not self.meta_path.exists() or (self.meta_dir.exists() and any(self.meta_dir.glob("*.json"))):
            return 0
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        t = pd.read_parquet(self.meta_path)
        for row in t.to_dict("records"):
            (self.meta_dir / f"{row['code']}.json").write_text(json.dumps(row, default=str))
        return len(t)

    def write_manifest(self, run: dict) -> Path:
        p = self.root / "manifests" / f"{run['run_id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(run, indent=2, default=str))
        return p


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
