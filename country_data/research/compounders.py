"""US "consistent compounder" metrics from SEC annual figures (plan phase 2; the stock-selection idea that
Breakout Capital describes: return on equity above the cost of equity across a full cycle, growth above nominal
GDP, low volatility of earnings growth).

  python -m country_data compounders

Built from exchange/USA/sec_annual.parquet (each figure as first filed), with gaps filled from the face statements
in sec_annual_checked.parquet when `python -m country_data fsds` has run. Per company, from its last five fiscal
years:
  roe_5y          mean return on equity: net income / average of opening and closing equity (equity > 0)
  roe_flag        "small or negative equity" when, in any of the five years, average equity was below 5% of total
                  assets or equity was not positive: ROE is then mostly a statement about the balance sheet
                  (buybacks, accumulated losses), not about profitability. Values are kept as computed, only flagged.
  roe_min_5y      the worst of those five years (a cycle test: one good year does not qualify)
  rev_cagr_5y     revenue growth, % a year over four intervals
  ni_cagr_5y      net income growth, % a year (only when both ends are positive)
  growth_vol_5y   standard deviation of yearly revenue growth (lower = steadier)
  gdp_hurdle_5y   US nominal GDP growth over the same years (World Bank, current US$)
  compounder      roe_5y >= 15%, roe_min_5y >= 10%, net income positive in all five years and revenue growth
                  above the nominal GDP hurdle. The thresholds are ours.
  known_from      the filing date of the latest annual report used (point in time)
Also writes compounders_us_history.parquet: the same metrics as of each fiscal year, for backtests.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir

ROE_MIN_MEAN, ROE_MIN_YEAR = 0.15, 0.10


def _pivot(a: pd.DataFrame) -> pd.DataFrame:
    a = a[a["metric"].isin(["revenue", "net_income", "equity", "total_assets"])].copy()
    a["fy"] = pd.to_datetime(a["end"]).dt.year
    p = a.sort_values("filed").pivot_table(index=["cik", "fy"], columns="metric", values="val", aggfunc="last")
    filed = a.groupby(["cik", "fy"])["filed"].max().rename("filed")
    return p.join(filed).reset_index().sort_values(["cik", "fy"])


def metrics(p: pd.DataFrame, hurdle: pd.Series) -> pd.DataFrame:
    """Rolling five-year metrics per company and fiscal year (p from _pivot)."""
    p = p.copy()
    g = p.groupby("cik")
    avg_eq = (p["equity"] + g["equity"].shift()) / 2
    p["roe"] = (p["net_income"] / avg_eq).where(avg_eq > 0)
    thin = (avg_eq <= 0) | (p["equity"] <= 0) | (avg_eq < 0.05 * p["total_assets"])
    p["rev_g"] = (p["revenue"] / g["revenue"].shift() - 1).where(g["revenue"].shift() > 0)
    consecutive = (p["fy"] - g["fy"].shift(4)) == 4  # five fiscal years with no gap
    r = lambda s, f: getattr(s.groupby(p["cik"]).rolling(5, min_periods=5), f)().droplevel(0)
    p["roe_5y"] = r(p["roe"], "mean")
    p["roe_min_5y"] = r(p["roe"], "min")
    p["growth_vol_5y"] = p["rev_g"].groupby(p["cik"]).rolling(4, min_periods=4).std().droplevel(0)
    p["ni_pos_5y"] = r((p["net_income"] > 0).astype(float), "min") == 1
    p["roe_flag"] = np.where(r(thin.astype(float), "max") == 1, "small or negative equity", "ok")
    rev0, ni0 = g["revenue"].shift(4), g["net_income"].shift(4)
    p["rev_cagr_5y"] = ((p["revenue"] / rev0) ** 0.25 - 1).where((rev0 > 0) & (p["revenue"] > 0))
    p["ni_cagr_5y"] = ((p["net_income"] / ni0) ** 0.25 - 1).where((ni0 > 0) & (p["net_income"] > 0))
    last = int(hurdle.index.max()) if len(hurdle) else 0  # fiscal years past the GDP data use the latest window
    hy = p["fy"].clip(upper=last)
    p["gdp_hurdle_5y"] = hy.map(lambda y: (hurdle.get(y, np.nan) / hurdle.get(y - 4, np.nan)) ** 0.25 - 1
                                if y in hurdle.index and (y - 4) in hurdle.index else np.nan)
    for c in ("roe_5y", "roe_min_5y", "growth_vol_5y", "rev_cagr_5y", "ni_cagr_5y"):
        p.loc[~consecutive, c] = np.nan
    p["compounder"] = ((p["roe_5y"] >= ROE_MIN_MEAN) & (p["roe_min_5y"] >= ROE_MIN_YEAR) & p["ni_pos_5y"]
                       & (p["rev_cagr_5y"] > p["gdp_hurdle_5y"])).astype("boolean")
    p.loc[p["roe_5y"].isna() | p["rev_cagr_5y"].isna() | p["gdp_hurdle_5y"].isna(), "compounder"] = pd.NA
    return p.rename(columns={"filed": "known_from"})


def run(root: Path, log=print) -> dict:
    from country_data.filings.sec import ticker_ciks
    from country_data.core.viewdata import Data
    usa = equity_dir(root) / "exchange" / "USA"
    a = pd.read_parquet(usa / "sec_annual.parquet")
    checked = usa / "sec_annual_checked.parquet"
    if checked.exists():  # companyfacts figures, gaps filled from the face statements (fsds.py)
        c = pd.read_parquet(checked)
        c = pd.DataFrame({"cik": c["cik"], "metric": c["metric"], "end": c["end"], "val": c["filled"],
                          "filed": c["filed_facts"].where(c["filed_facts"].notna(), c["filed_face"])})
        a = pd.concat([c, a[~a["metric"].isin(c["metric"].unique())][["cik", "metric", "end", "val", "filed"]]],
                      ignore_index=True)
        log(f"compounders: using companyfacts with gaps filled from face statements ({len(c):,} rows)")
    data = Data(Path(root))
    g = data.series("USA.MAC.NGDP_USD").dropna() if "USA.MAC.NGDP_USD" in data.codes else pd.Series(dtype=float)
    hurdle = pd.Series(g.to_numpy(), index=pd.DatetimeIndex(g.index).year)
    hist = metrics(_pivot(a), hurdle)
    cik_to_ticker = {}
    for t, c in ticker_ciks(root).items():
        cik_to_ticker.setdefault(c, t)
    universe = set(pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol"])["symbol"])
    sym = hist["cik"].map(cik_to_ticker).str.replace(".", "-", regex=False)
    hist["symbol"] = sym.where(sym.isin(universe))
    cols = ["cik", "symbol", "fy", "known_from", "revenue", "net_income", "equity", "total_assets", "roe", "roe_5y",
            "roe_min_5y", "roe_flag", "rev_cagr_5y", "ni_cagr_5y", "growth_vol_5y", "gdp_hurdle_5y", "compounder"]
    hist[cols].to_parquet(usa / "compounders_us_history.parquet", index=False)
    latest = hist.dropna(subset=["roe_5y"]).sort_values("fy").groupby("cik").tail(1)
    latest = latest[latest["fy"] >= pd.Timestamp.today().year - 2]  # stale filers (delisted, late) left out
    latest[cols].to_parquet(usa / "compounders_us.parquet", index=False)
    n = int(latest["compounder"].fillna(False).sum())
    linked = latest["symbol"].notna()
    log(f"compounders: {len(latest):,} US filers with five years of figures, {int(linked.sum()):,} in the price "
        f"universe; {n:,} pass the screen ({int(latest.loc[linked, 'compounder'].fillna(False).sum()):,} "
        f"of them listed in the universe)")
    return {"filers": len(latest), "compounders": n}



def run_india(root: Path, log=print) -> dict:
    """The same screen for Indian companies from the Scraper lake's annual statements (Screener figures, INR crore):
    consolidated where filed, else standalone; revenue = Sales (Revenue for banks and NBFCs); net income = Net
    Profit; equity = Equity Capital + Reserves. Hurdle: India's nominal GDP growth in rupees (World Bank current
    US$ times the average INR per USD of each year). Fiscal year = calendar year of the March (or other) year end.
    known_from = the lake's availability date of the latest annual figures used."""
    from country_data.core.viewdata import Data
    root = Path(root)
    ind = equity_dir(root) / "exchange" / "IND"
    f = pd.read_parquet(ind / "lake_fundamentals.parquet",
                        columns=["company_id", "basis", "period_type", "period_end", "value", "available_from", "name"])
    f = f[(f["period_type"] == "A") & f["name"].isin(["Sales", "Revenue", "Net Profit", "Equity Capital", "Reserves",
                                                     "Total Assets"])]
    f["fy"] = pd.to_datetime(f["period_end"]).dt.year
    # consolidated where the company files it for that year, else standalone
    has_c = f[f["basis"] == "C"].groupby(["company_id", "fy"]).size().rename("hc")
    f = f.join(has_c, on=["company_id", "fy"])
    f = f[(f["basis"] == "C") | f["hc"].isna()]
    w = f.pivot_table(index=["company_id", "fy"], columns="name", values="value", aggfunc="last")
    avail = f.groupby(["company_id", "fy"])["available_from"].max().rename("filed")
    w = w.join(avail).reset_index()
    rev = w["Sales"] if "Sales" in w else pd.Series(np.nan, index=w.index)
    if "Revenue" in w:
        rev = rev.combine_first(w["Revenue"])
    p = pd.DataFrame({"cik": w["company_id"], "fy": w["fy"], "revenue": rev, "net_income": w.get("Net Profit"),
                      "equity": w.get("Equity Capital", 0).fillna(0) + w.get("Reserves", 0).fillna(0),
                      "total_assets": w.get("Total Assets"), "filed": w["filed"]}).sort_values(["cik", "fy"])
    p.loc[p["equity"] == 0, "equity"] = np.nan
    data = Data(root)
    g = data.series("IND.MAC.NGDP_USD").dropna() if "IND.MAC.NGDP_USD" in data.codes else pd.Series(dtype=float)
    fx = data.per_usd("INR", "IND")
    gy = pd.Series(g.to_numpy(), index=pd.DatetimeIndex(g.index).year)
    if fx is not None and len(fx.dropna()):
        fy = fx.dropna()
        fy = fy.groupby(pd.DatetimeIndex(fy.index).year).mean()
        gy = (gy * fy.reindex(gy.index)).dropna()
    hist = metrics(p, gy)
    ids = pd.read_parquet(equity_dir(root) / "india_companies.parquet", columns=["symbol", "company_id"]).dropna()
    ids["company_id"] = ids["company_id"].astype(int)
    hist["symbol"] = hist["cik"].map(ids.drop_duplicates("company_id").set_index("company_id")["symbol"])
    cols = ["cik", "symbol", "fy", "known_from", "revenue", "net_income", "equity", "total_assets", "roe", "roe_5y",
            "roe_min_5y", "roe_flag", "rev_cagr_5y", "ni_cagr_5y", "growth_vol_5y", "gdp_hurdle_5y", "compounder"]
    hist = hist.rename(columns={"cik": "cik"})
    hist[cols].to_parquet(ind / "compounders_in_history.parquet", index=False)
    latest = hist.dropna(subset=["roe_5y"]).sort_values("fy").groupby("cik").tail(1)
    latest = latest[latest["fy"] >= pd.Timestamp.today().year - 2]
    latest[cols].to_parquet(ind / "compounders_in.parquet", index=False)
    n = int(latest["compounder"].fillna(False).sum())
    log(f"compounders (India): {len(latest):,} companies with five years of figures, {n:,} pass the screen; "
        f"hurdle (nominal GDP in INR, 5y) {latest['gdp_hurdle_5y'].median():.1%}")
    return {"companies": len(latest), "compounders": n}
