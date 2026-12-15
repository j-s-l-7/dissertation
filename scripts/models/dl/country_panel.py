"""Monthly country panel for the graph network and the allocation tests (config/dl_prereg.toml [graph], [allocation]).

Per market (the 19 benchmark indices of the sequence piece) and formation month-end t: index return in INR with the
FX known on each date (Data.values), 12-1 momentum, 1-month return, 3-month daily volatility (annualised), the
ladder panel's country inputs as known at t, and next month's INR return (the target; target months from 2024 are
dropped). Trade links: imports plus exports over the latest 12 months whose figures were public by t (known_from),
row-normalised over the 19 markets.

    ../venv/bin/python scripts/models/dl/country_panel.py   ->  data/curated/dl/country/{panel,edges}.parquet
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from seq_vol import benchmarks  # noqa: E402

from country_data.core.viewdata import Data  # noqa: E402

DATA = ROOT / "data"
OUT = DATA / "curated" / "dl" / "country"
COUNTRY = ["policy_rate", "yield_10y", "reer", "wui", "gpr", "credit_gap", "dsr", "cpi", "gdp_growth", "milex_gdp",
           "current_account", "scorecard_total"]
LAST_TARGET = pd.Timestamp("2023-12-31")


def market_rows(data: Data, iso3: str, code: str) -> pd.DataFrame:
    s, unit = data.values(code, True)
    assert unit == "INR", (code, unit)
    s = pd.Series(s).dropna().sort_index()
    s.index = pd.to_datetime(s.index)
    s = s[(s > 0) & (s.index.weekday < 5)]
    if iso3 == "ISR":  # non-session Fridays before 2026 (known issue isr-index-fridays)
        s = s[~((s.index.weekday == 4) & (s.index < pd.Timestamp("2026-01-05")))]
    daily = np.log(s).diff()
    m = s.resample("ME").last()
    r = m.pct_change()
    vol = daily.rolling(63, min_periods=40).std().resample("ME").last() * np.sqrt(252)
    out = pd.DataFrame({"iso3": iso3, "month": m.index, "ret_1m": r.values,
                        "mom_12_1": ((1 + r).rolling(11).apply(np.prod, raw=True).shift(1) - 1).values,
                        "vol_3m": vol.reindex(m.index).values, "ret_next": r.shift(-1).values})
    return out[out["month"] + pd.offsets.MonthEnd(1) <= LAST_TARGET]


def country_inputs() -> pd.DataFrame:
    import pyarrow.dataset as ds
    t = ds.dataset(DATA / "curated" / "ml" / "panel", format="parquet").to_table(columns=["iso3", "month", *COUNTRY])
    p = t.to_pandas()
    p["month"] = pd.to_datetime(p["month"]) + pd.offsets.MonthEnd(0)
    return p.groupby(["iso3", "month"], observed=True)[COUNTRY].first().reset_index()  # constant within market-month


def edges(nodes: list[str], months: pd.DatetimeIndex) -> pd.DataFrame:
    t = pd.read_parquet(DATA / "curated" / "dyads" / "dyad_month_trade.parquet")
    t = t[t["a"].isin(nodes) & t["b"].isin(nodes) & (t["a"] != t["b"])].copy()
    t["month"], t["known_from"] = pd.to_datetime(t["month"]), pd.to_datetime(t["known_from"])
    t["trade"] = t[["imports_cif_usd", "exports_fob_usd"]].sum(axis=1, min_count=1)
    t = t.sort_values(["a", "b", "month"])
    t["trade_12m"] = t.groupby(["a", "b"])["trade"].transform(lambda x: x.rolling(12, min_periods=6).sum())
    t = t.dropna(subset=["trade_12m"])
    out = []
    for T in months:
        k = t[t["known_from"] <= T].groupby(["a", "b"]).tail(1)  # latest window whose last month was public by T
        k = k[k["month"] >= T - pd.DateOffset(months=18)]  # drop stale pairs
        if k.empty:
            continue
        w = k["trade_12m"] / k.groupby("a")["trade_12m"].transform("sum")
        out.append(pd.DataFrame({"month": T, "a": k["a"].to_numpy(), "b": k["b"].to_numpy(), "w": w.to_numpy()}))
    return pd.concat(out, ignore_index=True)


def main():
    data = Data(DATA)
    bm = benchmarks()
    p = pd.concat([market_rows(data, i, c) for i, c in bm], ignore_index=True)
    p = p.merge(country_inputs(), on=["iso3", "month"], how="left")
    p = p.dropna(subset=["ret_1m"])
    OUT.mkdir(parents=True, exist_ok=True)
    p.to_parquet(OUT / "panel.parquet", index=False)
    months = pd.DatetimeIndex(sorted(p["month"].unique()))
    e = edges([i for i, _ in bm], months)
    e.to_parquet(OUT / "edges.parquet", index=False)
    per = p.dropna(subset=["ret_next"]).groupby("month")["iso3"].nunique()
    print(f"panel {len(p):,} market-months, {p['iso3'].nunique()} markets, {p['month'].min().date()} to {p['month'].max().date()}; "
          f"markets per month from 2000: min {per[per.index >= '2000'].min()}, median {per[per.index >= '2000'].median():.0f}")
    print("country inputs non-missing share:", p[COUNTRY].notna().mean().round(2).to_dict())
    print(f"edges {len(e):,} rows, months {e['month'].nunique()}, from {e['month'].min().date()}")


if __name__ == "__main__":
    main()
