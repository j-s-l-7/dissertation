"""Data layer for the viewer API: reads the parquet store, converts to INR, builds country profiles."""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .catalogue import load_series
from .store import Store

CONVERTIBLE = {"price_index", "total_return_index", "etf_total_return", "etf_price", "commodity_price"}


class Data:
    def __init__(self, root: Path):
        self.root, self.store = Path(root), Store(root)
        self.catalogue = {s.code: s for s in load_series()}
        self.meta = self.store.series_table()
        self.codes = set(self.meta["code"]) if len(self.meta) else set()

    @lru_cache(maxsize=512)
    def series(self, code: str) -> pd.Series:
        return self.store.read(self.catalogue[code])

    def inr_per_unit(self, currency: str) -> pd.Series | None:
        """INR per 1 unit of `currency`, daily, from Yahoo FX (USD/INR from 2003-12)."""
        usdinr = self.series("IND.FX.USDINR") if "IND.FX.USDINR" in self.codes else None
        if usdinr is None or usdinr.empty:
            return None
        if currency == "INR":
            return pd.Series(1.0, index=usdinr.index)
        if currency == "USD":
            return usdinr
        for s in self.catalogue.values():
            if s.layer == "fx" and s.code in self.codes and currency in s.unit:
                fx = self.series(s.code)
                both = pd.concat([usdinr, fx], axis=1, join="inner").dropna()
                if s.unit.startswith(f"{currency} per USD"):
                    return both.iloc[:, 0] / both.iloc[:, 1]
                if s.unit.startswith(f"USD per {currency}"):
                    return both.iloc[:, 0] * both.iloc[:, 1]
        return None

    def values(self, code: str, inr: bool) -> tuple[pd.Series, str]:
        s, spec = self.series(code), self.catalogue[code]
        native = spec.currency if spec.kind in CONVERTIBLE and spec.currency else spec.unit
        if not inr or spec.kind not in CONVERTIBLE or not spec.currency or spec.currency == "INR":
            return s, native
        fx = self.inr_per_unit(spec.currency)
        if fx is None:
            return s, f"{spec.currency} (no INR conversion available)"
        # FX known on or before each date (no look-ahead), within 7 days
        fx = fx.sort_index()
        aligned = pd.merge_asof(s.rename("v").to_frame(), fx.rename("fx").to_frame(), left_index=True,
                                right_index=True, direction="backward", tolerance=pd.Timedelta(days=7))
        out = (aligned["v"] * aligned["fx"]).dropna()
        return out, "INR"

    def profile(self, iso: str) -> dict:
        rows = []
        for code in sorted(c for c in self.codes if c.startswith(iso + ".")):
            spec = self.catalogue.get(code)
            if spec is None:
                continue
            s = self.series(code)
            if s.empty:
                continue
            prev = s[s.index <= s.index[-1] - pd.DateOffset(years=1)]
            rows.append({"code": code, "layer": spec.layer, "name": spec.name, "unit": spec.unit, "kind": spec.kind,
                         "last_date": s.index[-1].date().isoformat(), "last": _num(s.iloc[-1]),
                         "year_ago": _num(prev.iloc[-1]) if len(prev) else None})
        out = {"series": rows, "politics": [], "geography": [], "geo_facts": None, "leaders": []}
        tdir = self.root / "curated" / "text"
        for kind in ("politics", "geography"):
            p = tdir / f"{kind}_{iso}.parquet"
            if p.exists():
                out[kind] = pd.read_parquet(p).drop(columns=["licence"], errors="ignore").to_dict("records")
        p = tdir / "geo_facts.parquet"
        if p.exists():
            g = pd.read_parquet(p)
            g = g[g["country_iso3"] == iso]
            out["geo_facts"] = g.iloc[0].to_dict() if len(g) else None
        p = self.root / "curated" / "events" / "leaders.parquet"
        if p.exists():
            lead = pd.read_parquet(p)
            out["leaders"] = lead[lead["country_iso3"] == iso][["role", "person", "start", "end"]].to_dict("records")
        return out


def _num(x) -> float | None:
    x = float(x)
    return None if math.isnan(x) else x


def _clean(obj):
    """JSON-safe: NaN/NaT -> null, timestamps -> ISO strings."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if obj is pd.NaT:
        return None
    return obj
