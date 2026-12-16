"""Bottom-up market valuation from the companies stored here: each month end, the aggregate earnings yield is the sum
of trailing earnings over the sum of market values, losses included, across listed primary common stocks with both
(as Shiller's index-level earnings yield, but over the whole stored market rather than an index).

India (the Scraper lake, point in time):
  earnings      trailing twelve months, from the newest of (a) the last fiscal year and (b) the last four consecutive
                quarters (the lake holds about 13 quarters per company, from 2023, so before mid-2024 this is the last
                fiscal year, up to about 15 months old: the ratio lags in that period, e.g. P/E 63 in May 2021 is
                FY2020 earnings against May 2021 prices; no level jump at the switch), each figure counted only from its available_from date; consolidated where the company
                reports consolidated figures at that date, else standalone (never mixed within a window); "Profit for
                EPS" (attributable to shareholders) where reported, else "Net Profit"; crore = 1e7 rupees. Earnings
                whose period ended more than 18 months before the month end are dropped as stale (18, not 15: the FY2020
                results came late under the COVID extensions).
  market value  the bhavcopy close (unadjusted) on the last trading day in the 10 days to the month end, times the
                newest share count available by then (as_of within 400 days).

Output: data/curated/equity/valuation.parquet, one row per market and month end: earn_yield (pct), pe, n (companies
with earnings), n_priced (companies with a market value, i.e. a price and a share count: for India about 680 in 2017
and 2,370 in 2026, because the lake's share counts start in 2017), coverage (share of that priced market value with
earnings; not a share of the whole exchange). Months with fewer than MIN_COMPANIES companies with earnings or under MIN_COVERAGE of the priced market value are
not written (India before 2017: share counts start then). Built by `python -m country_data bulk valuation` (also at the end of `bulk breadth`, which the Sunday
block runs); read by the `eqval` fetcher ("IND:earn_yield").
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.exchanges import exchange_dir
from country_data.equity.prices import equity_dir, price_path

STALE_EARNINGS_DAYS = 550
PRICE_WINDOW_DAYS = 10
SHARES_MAX_AGE_DAYS = 400
MIN_COMPANIES = 200
MIN_COVERAGE = 0.8


def _india_earnings(ex: Path) -> pd.DataFrame:
    """TTM earnings candidates: company_id, basis, period_end, avail, ttm (rupees)."""
    f = pd.read_parquet(ex / "lake_fundamentals.parquet",
                        columns=["company_id", "basis", "period_type", "period_end", "value", "available_from",
                                 "section", "name"])
    f = f[f["name"].isin(["Net Profit", "Profit for EPS"])
          & (((f["section"] == "profit-loss") & (f["period_type"] == "A"))
             | ((f["section"] == "quarters") & (f["period_type"] == "Q")))].copy()
    for c in ("section", "name", "basis", "period_type"):
        f[c] = f[c].astype(str)
    f["period_end"] = pd.to_datetime(f["period_end"]).astype("datetime64[ns]")
    f["available_from"] = pd.to_datetime(f["available_from"]).astype("datetime64[ns]")
    f["value"] = f["value"].astype(float) * 1e7
    # one line per company, basis and statement: Profit for EPS where it is reported for every period, else Net Profit
    key = ["company_id", "basis", "section"]
    full = f.groupby(key + ["name"]).size().unstack("name")
    use = np.where(full.get("Profit for EPS", 0).fillna(0) >= full.get("Net Profit", 0).fillna(0),
                   "Profit for EPS", "Net Profit")
    pick = pd.DataFrame({"pick": use}, index=full.index).reset_index()
    f = f.merge(pick, on=key)
    f = f[f["name"] == f["pick"]]
    annual = f[f["section"] == "profit-loss"][["company_id", "basis", "period_end", "available_from", "value"]]
    q = f[f["section"] == "quarters"].sort_values(["company_id", "basis", "period_end"])
    g = q.groupby(["company_id", "basis"])
    q = q.assign(ttm=g["value"].transform(lambda s: s.rolling(4).sum()), first=g["period_end"].shift(3))
    q["avail"] = q.groupby(["company_id", "basis"])["available_from"].transform(
        lambda s: s.astype("int64").rolling(4).max()).astype("datetime64[ns]")
    span = (q["period_end"] - q["first"]).dt.days
    q = q[q["ttm"].notna() & span.between(260, 290)]  # four consecutive quarters
    cand = pd.concat([annual.rename(columns={"available_from": "avail", "value": "ttm"}),
                      q[["company_id", "basis", "period_end", "avail", "ttm"]]], ignore_index=True)
    return cand.dropna(subset=["avail", "ttm"])


def _month_ends(start: str, last: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(start, last, freq="ME").astype("datetime64[ns]")


def _close_at_month_ends(root: Path, iso3: str, symbols: list[str], ends: pd.DatetimeIndex) -> pd.DataFrame:
    rows = []
    for s in symbols:
        p = price_path(root, iso3, s)
        if not p.exists():
            continue
        px = pd.read_parquet(p, columns=["date", "close"]).dropna()
        if px.empty:
            continue
        px["date"] = pd.to_datetime(px["date"]).astype("datetime64[ns]")
        px = px.sort_values("date")
        m = pd.merge_asof(pd.DataFrame({"t": ends}), px.rename(columns={"date": "t_px"}), left_on="t",
                          right_on="t_px", direction="backward", tolerance=pd.Timedelta(days=PRICE_WINDOW_DAYS))
        m = m.dropna(subset=["close"])
        if len(m):
            rows.append(m.assign(symbol=s)[["symbol", "t", "close"]])
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["symbol", "t", "close"])


def india(root: Path, log=print) -> pd.DataFrame:
    eq, ex = equity_dir(root), exchange_dir(root, "IND")
    co = pd.read_parquet(eq / "india_companies.parquet",
                         columns=["symbol", "company_id", "security_type", "listing_type"])
    co = co[(co["security_type"] == "Common") & (co["listing_type"] == "primary") & co["company_id"].notna()].copy()
    co["company_id"] = co["company_id"].astype(int)
    cand = _india_earnings(ex)
    cand["company_id"] = cand["company_id"].astype(int)
    shares = pd.read_parquet(ex / "shares_outstanding.parquet", columns=["company_id", "as_of", "shares",
                                                                          "available_from"])
    shares = shares.dropna()
    shares["company_id"] = shares["company_id"].astype(int)
    shares["available_from"] = pd.to_datetime(shares["available_from"]).astype("datetime64[ns]")
    shares["as_of"] = pd.to_datetime(shares["as_of"]).astype("datetime64[ns]")
    shares = shares.sort_values("available_from")

    last_px = max(pd.read_parquet(price_path(root, "IND", s), columns=["date"])["date"].max()
                  for s in co["symbol"].head(50) if price_path(root, "IND", s).exists())
    ends = _month_ends("2015-06-30", pd.Timestamp(last_px))
    px = _close_at_month_ends(root, "IND", co["symbol"].tolist(), ends).merge(co[["symbol", "company_id"]], on="symbol")
    px["t"] = px["t"].astype("datetime64[ns]")
    px = px.sort_values("t")
    px = pd.merge_asof(px, shares.rename(columns={"available_from": "t_sh"}), left_on="t", right_on="t_sh",
                       by="company_id", direction="backward")
    px = px[(px["t"] - px["as_of"]).dt.days.between(0, SHARES_MAX_AGE_DAYS)]
    px["mcap"] = px["close"].astype(float) * px["shares"].astype(float)
    px = px[px["mcap"] > 0]

    out = []
    for t in ends:
        c = cand[(cand["avail"] <= t) & ((t - cand["period_end"]).dt.days <= STALE_EARNINGS_DAYS)]
        c = c.sort_values("period_end").groupby(["company_id", "basis"]).tail(1)
        c = c.assign(pref=(c["basis"] != "C").astype(int)).sort_values("pref").groupby("company_id").head(1)
        m = px[px["t"] == t]
        if m.empty:
            continue
        j = m.merge(c[["company_id", "ttm"]], on="company_id", how="left")
        has = j["ttm"].notna()
        e, v = j.loc[has, "ttm"].sum(), j.loc[has, "mcap"].sum()
        out.append({"iso3": "IND", "month": t, "earn_yield": 100 * e / v if v else np.nan,
                    "pe": v / e if e > 0 else np.nan, "n": int(has.sum()), "n_priced": int(len(j)),
                    "coverage": v / j["mcap"].sum(), "mcap_local": j["mcap"].sum()})
    tab = pd.DataFrame(out)
    if len(tab):
        tab = tab[(tab["n"] >= MIN_COMPANIES) & (tab["coverage"] >= MIN_COVERAGE)].reset_index(drop=True)
    if len(tab):
        log(f"valuation IND: {len(tab)} months {tab['month'].min().date()} .. {tab['month'].max().date()}; latest "
            f"earnings yield {tab['earn_yield'].iat[-1]:.2f}% (P/E {tab['pe'].iat[-1]:.1f}), {tab['n'].iat[-1]:,} of "
            f"{tab['n_priced'].iat[-1]:,} companies, {100 * tab['coverage'].iat[-1]:.1f}% of market value")
    return tab


BUILDERS = {"IND": india}


def run(root: Path, log=print) -> int:
    parts = []
    for iso3, fn in BUILDERS.items():
        try:
            parts.append(fn(Path(root), log=log))
        except Exception as e:  # one market must not stop the others
            log(f"valuation {iso3}: FAILED {type(e).__name__}: {e}")
    tab = pd.concat([p for p in parts if len(p)], ignore_index=True) if parts else pd.DataFrame()
    if tab.empty:
        return 0
    path = equity_dir(Path(root)) / "valuation.parquet"
    tmp = path.with_name(f"{path.name}.part")
    tab.to_parquet(tmp, index=False)
    tmp.replace(path)
    return len(tab)
