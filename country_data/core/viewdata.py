"""Data layer for the viewer API: reads the parquet store, converts to INR, builds country profiles."""
from __future__ import annotations

import math
from datetime import date
import re
from functools import lru_cache
from pathlib import Path

import pandas as pd

from country_data.core.catalogue import load_series
from country_data.core.store import Store

# Monthly FX segments (before BIS daily starts) are dated at month end, so a price can sit up to a month after
# its FX point. Backward only: FX known on or before each date, never after.
FX_TOLERANCE = pd.Timedelta(days=40)


def ns(s: pd.Series) -> pd.Series:
    """Same datetime unit on both sides of merge_asof (pandas 3 parses dates at ms or us depending on source)."""
    out = s.copy()
    out.index = pd.DatetimeIndex(out.index).as_unit("ns")
    return out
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

    # Which FX layers to splice, highest priority first: BIS daily wherever it exists, Yahoo only after BIS's
    # last published day (BIS lags about a week), BIS monthly averages only before BIS daily begins.
    FX_PRIORITY = ("fx_bis", "fx", "fx_bis_monthly")

    # Single-country euro-area series use their own BIS series, which before 1999 moves with the legacy
    # currency (DEM, FRF, ITL, NLG, IEP). Multi-country euro series (EMU) keep the synthetic euro.
    @property
    def legacy_euro(self) -> set[str]:
        return {s.country_iso3 for s in self.catalogue.values()
                if s.layer == "fx_bis" and s.unit == "EUR per USD" and s.country_iso3 != "EMU"}

    @lru_cache(maxsize=64)
    def per_usd(self, currency: str, country: str | None = None) -> pd.Series | None:
        """Units of `currency` per 1 USD over the longest history the stored FX layers allow."""
        parts: dict[str, pd.Series] = {}
        legacy = currency == "EUR" and country in self.legacy_euro
        for s in self.catalogue.values():
            if s.layer not in self.FX_PRIORITY or s.code not in self.codes:
                continue
            if s.layer == "fx_bis" and s.unit == "EUR per USD" and s.country_iso3 != (country if legacy else "EMU"):
                continue
            m = re.match(r"([A-Z]{3}) per ([A-Z]{3})", s.unit)
            if not m:
                continue
            num, den = m.groups()
            if (num, den) == (currency, "USD"):
                parts[s.layer] = self.series(s.code)
            elif (num, den) == ("USD", currency):
                parts[s.layer] = 1 / self.series(s.code)
        out = None
        for layer in self.FX_PRIORITY:
            p = parts.get(layer)
            if p is None or p.empty:
                continue
            if out is None:
                out = p
            else:
                lo, hi = out.index.min(), out.index.max()
                out = pd.concat([p[p.index < lo], out, p[p.index > hi]])
        return None if out is None else ns(out).sort_index()

    @lru_cache(maxsize=64)
    def inr_per_unit(self, currency: str, country: str | None = None) -> pd.Series | None:
        """INR per 1 unit of `currency`: BIS USD/INR daily from 1973 (monthly from 1957), then Yahoo.
        `country` selects the legacy-currency EUR series for single-country euro-area instruments."""
        inr = self.per_usd("INR")
        if inr is None or inr.empty:
            return None
        if currency == "INR":
            return pd.Series(1.0, index=inr.index)
        if currency == "USD":
            return inr
        other = self.per_usd(currency, country)
        if other is None or other.empty:
            return None
        m = pd.merge_asof(inr.rename("inr").to_frame(), other.rename("c").to_frame(), left_index=True,
                          right_index=True, direction="backward", tolerance=FX_TOLERANCE)
        return (m["inr"] / m["c"]).dropna()

    def values(self, code: str, inr: bool) -> tuple[pd.Series, str]:
        s, spec = self.series(code), self.catalogue[code]
        native = spec.currency if spec.kind in CONVERTIBLE and spec.currency else spec.unit
        if not inr or spec.kind not in CONVERTIBLE or not spec.currency or spec.currency == "INR":
            return s, native
        fx = self.inr_per_unit(spec.currency, spec.country_iso3)
        if fx is None:
            return s, f"{spec.currency} (no INR conversion available)"
        # FX known on or before each date (no look-ahead)
        fx, s = ns(fx).sort_index(), ns(s)
        aligned = pd.merge_asof(s.rename("v").to_frame(), fx.rename("fx").to_frame(), left_index=True,
                                right_index=True, direction="backward", tolerance=FX_TOLERANCE)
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
        p = self.root / "curated" / "events" / "leaders_current.parquet"
        if p.exists():
            lead = pd.read_parquet(p)
            out["leaders"] = (lead[lead["country_iso3"] == iso].sort_values("order")
                              [["title", "person", "cia_updated"]].to_dict("records"))
        return out


def _num(x) -> float | None:
    x = float(x)
    return None if math.isnan(x) else x


def _clean(obj):
    """JSON-safe: NaN/NaT/NA -> null, timestamps and dates -> ISO strings."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if obj is pd.NaT or obj is pd.NA:
        return None
    if isinstance(obj, date):  # datetime.date cells, e.g. coverage "earliest"
        return obj.isoformat()
    return obj
