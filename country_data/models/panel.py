"""The training panel every model reads: one row per company and month, features known at that month's end,
target = next month's return. No package beyond pandas/pyarrow is needed to build it.

  python -m country_data ml-panel

Writes data/curated/ml/panel/<ISO3>.parquet and data/curated/ml/panel_meta.json (feature list, lags, row counts).

Features (all known by the end of month t; `available_from` is that day):
  stock     the monthly characteristics (characteristics/<ISO3>.parquet) ranked within market and month to
            [-1, 1] (Gu, Kelly and Xiu 2020); missing values set to 0, the cross-sectional median, with a
            missing-flag count kept
  market    the market's equal-weight return over the last 1 and 12 months (country_sector "All sectors (listed
            today)"), the stock's sector
  country   last value published by the end of month t, using publication lags: monthly series 1 month
            (policy rate, 10y yield, REER vs its 10-year mean, WUI, GPR), quarterly BIS series 2 quarters (credit
            gap, debt service ratio), annual World Bank/SIPRI series dated 30 June of the next year (inflation,
            growth, military spending % GDP, current account), and the scorecard total for year t-1 from its
            30 June date
  global    VIX month-end, Brent 12-month change, global GPR (lag 1 month)
Target: ret_next = the stock's return in month t+1 (adjusted close), only where month t+1 follows t directly.
The current, unfinished month is dropped (its "return" would cover only the days so far).
Rows: primary common stock with adjusted prices (Brazil's raw delisted prices and unadjusted Taiwan rows excluded).
Today's data-quality flag is NOT used to filter (it is computed over each stock's full history: look-ahead).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir

STOCK_FEATURES = ["ret_1m", "mom_12_1", "mom_6_1", "vol_3m", "max_ret_1m", "skew_12m", "high52", "zero_ret_3m",
                  "amihud_3m", "spread_cs_1m", "spread_ar_1m", "spread_cs_12m", "spread_ar_12m", "beta_36m", "ivol_36m"]
MONTHLY = {"policy_rate": "RATE.POLICY", "yield_10y": "YLD.10Y", "reer": "EER.REAL_BROAD", "wui": "POL.WUI_M",
           "gpr": "POL.GPR"}
QUARTERLY = {"credit_gap": "FIN.CREDIT_GAP", "dsr": "FIN.DSR"}
ANNUAL = {"cpi": "MAC.CPI", "gdp_growth": "MAC.GDPGR", "milex_gdp": "DEF.MILEX_GDP", "current_account": "MAC.CA"}
GLOBAL = {"vix": "USA.VOL.VIX", "brent": "WLD.CMD.BRENT", "gpr_global": "WLD.POL.GPR"}


def out_dir(root: Path) -> Path:
    d = Path(root) / "curated" / "ml"
    (d / "panel").mkdir(parents=True, exist_ok=True)
    return d


def rank_normalise(df: pd.DataFrame, cols: list[str], by: list[str]) -> pd.DataFrame:
    """Cross-sectional ranks mapped to [-1, 1] within each group; missing stays missing (filled later)."""
    out = df.copy()
    g = out.groupby(by)
    for c in cols:
        r = g[c].rank(method="average")
        n = g[c].transform("count")
        out[c] = np.where(n > 1, 2 * (r - 1) / (n - 1).where(n > 1) - 1, 0.0)
        out.loc[df[c].isna(), c] = np.nan
    return out


def _monthly_known(data, code: str, lag_months: int, months: pd.DatetimeIndex, how: str = "level") -> pd.Series:
    """Value known at each month end: the series shifted by its publication lag, carried forward."""
    if code not in data.codes:
        return pd.Series(np.nan, index=months)
    s = data.series(code).dropna()
    s.index = pd.DatetimeIndex(s.index)
    m = s.resample("ME").last().dropna()
    if how == "vs10y":
        m = m / m.rolling(120, min_periods=60).mean() - 1
    elif how == "chg12":
        m = m / m.shift(12) - 1
    m.index = m.index + pd.offsets.MonthEnd(lag_months)
    return m.reindex(months, method="ffill")


def _annual_known(data, code: str, months: pd.DatetimeIndex) -> pd.Series:
    """Annual value for year y becomes known on 30 June of y+1."""
    if code not in data.codes:
        return pd.Series(np.nan, index=months)
    s = data.series(code).dropna()
    s.index = pd.DatetimeIndex(s.index)
    known = pd.Series(s.to_numpy(), index=[pd.Timestamp(d.year + 1, 6, 30) for d in s.index]).sort_index()
    known = known[~known.index.duplicated(keep="last")]
    return known.reindex(months.union(known.index)).ffill().reindex(months)


def country_features(data, iso3: str, months: pd.DatetimeIndex, scorecard: pd.DataFrame | None) -> pd.DataFrame:
    f = pd.DataFrame(index=months)
    for name, suf in MONTHLY.items():
        f[name] = _monthly_known(data, f"{iso3}.{suf}", 1, months, "vs10y" if name == "reer" else "level")
    for name, suf in QUARTERLY.items():
        f[name] = _monthly_known(data, f"{iso3}.{suf}", 6, months)
    for name, suf in ANNUAL.items():
        f[name] = _annual_known(data, f"{iso3}.{suf}", months)
    if scorecard is not None and len(scorecard):
        sc = scorecard[scorecard["iso3"] == iso3][["as_of", "total"]].dropna()
        known = pd.Series(sc["total"].to_numpy(), index=pd.to_datetime(sc["as_of"])).sort_index()
        f["scorecard_total"] = known.reindex(months.union(known.index)).ffill().reindex(months)
    return f


def build(root: Path, countries: list[str] | None = None, log=print) -> dict:
    from country_data.equity.summaries import ALL_LISTED, universe
    from country_data.core.viewdata import Data
    root = Path(root)
    data = Data(root)
    d = equity_dir(root)
    u, cls = universe(root)
    ok = cls[(cls["listing_type"] == "primary") & (cls["security_type"] == "Common") & cls["adjusted"].astype(bool)]
    sector = ok.set_index("symbol")["sector"]
    cs = pd.read_parquet(d / "country_sector.parquet")
    cs["month"] = pd.to_datetime(cs["month"])
    mk = cs[cs["sector"] == ALL_LISTED]
    scp = root / "curated" / "scorecard" / "scorecard.parquet"
    scorecard = pd.read_parquet(scp) if scp.exists() else None
    out = out_dir(root)
    files = sorted((d / "characteristics").glob("*.parquet"))
    # Pinned to the markets of the registered panel (config/ml_prereg.toml): the top-50 expansion of 2026-12-07 adds
    # markets to the store, which must not silently enter a rebuilt panel. Pass `countries` to choose explicitly.
    from country_data.core.universe import load as universe_load
    registered = {row[1] for row in universe_load()["existing"]}
    files = [f for f in files if f.stem in (set(countries) if countries else registered)]
    allm = pd.date_range("1960-01-31", pd.Timestamp.today() + pd.offsets.MonthEnd(0), freq="ME")
    glob_f = pd.DataFrame({"vix": _monthly_known(data, GLOBAL["vix"], 0, allm),
                           "brent_chg12": _monthly_known(data, GLOBAL["brent"], 0, allm, "chg12"),
                           "gpr_global": _monthly_known(data, GLOBAL["gpr_global"], 1, allm)})
    today = pd.Timestamp.today().normalize()
    last_complete = today if today == today + pd.offsets.MonthEnd(0) else today - pd.offsets.MonthEnd(1)
    meta_path = out / "panel_meta.json"
    counts = json.loads(meta_path.read_text()).get("counts", {}) if meta_path.exists() and countries else {}
    for f in files:
        iso3 = f.stem
        p = pd.read_parquet(f)
        p = p[p["symbol"].isin(sector.index)].sort_values(["symbol", "month"])
        if p.empty:
            continue
        p["month"] = pd.to_datetime(p["month"]).astype("datetime64[ns]")
        p = p[p["month"] <= last_complete]
        nxt = p.groupby("symbol")["month"].shift(-1)
        p["ret_next"] = p.groupby("symbol")["ret_1m"].shift(-1).where(nxt == p["month"] + pd.offsets.MonthEnd(1))
        feats = [c for c in STOCK_FEATURES if c in p]
        p["n_missing"] = p[feats].isna().sum(axis=1)
        p = rank_normalise(p, feats, ["month"])
        p[feats] = p[feats].fillna(0.0).astype("float32")
        m = mk[mk["iso3"] == iso3].set_index("month")["ew_ret_local"].sort_index()
        p["mkt_ret_1m"] = p["month"].map(m)
        p["mkt_ret_12m"] = p["month"].map((1 + m).rolling(12, min_periods=12).apply(np.prod, raw=True) - 1)
        months = pd.DatetimeIndex(sorted(p["month"].unique()))
        cf = country_features(data, iso3, months, scorecard)
        p = p.merge(cf, left_on="month", right_index=True, how="left")
        p = p.merge(glob_f, left_on="month", right_index=True, how="left")
        p["iso3"] = iso3
        p["sector"] = p["symbol"].map(sector)
        p.to_parquet(out / "panel" / f"{iso3}.parquet", index=False)
        counts[iso3] = {"rows": int(len(p)), "with_target": int(p["ret_next"].notna().sum()),
                        "first": str(p["month"].min().date()), "last": str(p["month"].max().date())}
        log(f"{iso3}: {counts[iso3]['rows']:,} rows ({counts[iso3]['with_target']:,} with a next-month return), "
            f"{counts[iso3]['first']} to {counts[iso3]['last']}")
    meta = {"stock_features": STOCK_FEATURES, "country_features": [*MONTHLY, *QUARTERLY, *ANNUAL, "scorecard_total"],
            "market_features": ["mkt_ret_1m", "mkt_ret_12m"], "global_features": ["vix", "brent_chg12", "gpr_global"],
            "target": "ret_next", "lags": {"monthly": "1 month", "quarterly BIS": "2 quarters",
                                           "annual": "30 June of the next year", "scorecard": "its 30 June as_of"},
            "last_complete_month": str(last_complete.date()), "counts": dict(sorted(counts.items()))}
    meta_path.write_text(json.dumps(meta, indent=1))
    total = sum(c["rows"] for c in counts.values())
    log(f"ML panel: {total:,} company-months in {len(counts)} markets -> {out / 'panel'}")
    return meta
