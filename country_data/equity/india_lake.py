"""India from the Scraper lake snapshot (NSE bhavcopy, corporate actions, Screener fundamentals, shares outstanding).

  python -m country_data india [--snapshot PATH]

The lake (~/Ideation-data/snapshots/<id>, written by the Scraper project) is point-in-time: every row carries
`available_from`. This module reads it without changing it and writes, in this store's layout:
  equity/india_companies.parquet         every NSE equity security that traded since 2010: listed companies under
                                         their Yahoo-style symbol (<NSE>.NS), delisted ones as IND:<symbol>
  equity/prices/IND/<symbol>.parquet     daily OHLCV from the bhavcopy; adj_close applies the lake's corporate-
                                         action factors (dividends, splits, bonuses; "apply" rows only) backwards
  equity/exchange/IND/lake_fundamentals.parquet   Screener statement items (annual and quarterly, consolidated C
                                         and standalone S) with the date each became available
  equity/exchange/IND/shares_outstanding.parquet  share counts with dates (point-in-time market cap is possible)
  equity/exchange/IND/shareholding.parquet        promoter/FII/DII/public holdings by quarter
  equity/exchange/IND/earnings_dates.parquet      results dates
  equity/actions/IND/<symbol>.parquet    dividends per share and splits, rebuilt from the lake's factors (for the
                                         trailing dividend yield; the factors themselves already sit in adj_close)
Sectors: the lake's NSE macro-sectors are mapped to the Yahoo sector names used for the other markets (mapping
below); the NSE labels are kept as the industry detail. Check: daily returns vs the lake's own Yahoo adjusted
closes (yf_adj_close) on the days both have.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import action_path, equity_dir, price_path

SNAPSHOT_ROOT = Path.home() / "Ideation-data" / "snapshots"
SECTOR_MAP = {"Consumer Discretionary": "Consumer Cyclical", "Industrials": "Industrials", "Commodities": "Basic Materials",
              "Financial Services": "Financial Services", "Healthcare": "Healthcare",
              "Fast Moving Consumer Goods": "Consumer Defensive", "Services": "Industrials",
              "Information Technology": "Technology", "Utilities": "Utilities", "Energy": "Energy",
              "Telecommunication": "Communication Services", "Diversified": "Industrials"}
PRICE_COLS = ["symbol", "date", "open", "high", "low", "close", "adj_close", "volume", "available_from"]


def latest_snapshot() -> Path:
    snaps = sorted(p for p in SNAPSHOT_ROOT.glob("*") if (p / "manifest.json").exists())
    if not snaps:
        raise FileNotFoundError(f"no lake snapshot under {SNAPSHOT_ROOT}")
    return snaps[-1]


def companies_path(root: Path) -> Path:
    return equity_dir(root) / "india_companies.parquet"


def load(root: Path) -> pd.DataFrame:
    p = companies_path(root)
    return pd.read_parquet(p) if p.exists() else pd.DataFrame()


def adjust(px: pd.DataFrame, factors: pd.DataFrame) -> np.ndarray:
    """Backward adjustment: each close times the product of the factors whose ex-date is after it."""
    if factors.empty:
        return px["close"].to_numpy(dtype=float)
    f = factors.sort_values("ex_date")
    ex = pd.to_datetime(f["ex_date"]).to_numpy(dtype="datetime64[ns]")
    cum_after = np.cumprod(f["factor"].to_numpy(dtype=float)[::-1])[::-1]  # product over factors from i onwards
    d = pd.to_datetime(px["date"]).to_numpy(dtype="datetime64[ns]")
    i = np.searchsorted(ex, d, side="right")  # first factor with ex_date > date
    mult = np.where(i < len(ex), cum_after[np.minimum(i, len(ex) - 1)], 1.0)
    return px["close"].to_numpy(dtype=float) * mult


def corporate_actions(px: pd.DataFrame, factors: pd.DataFrame) -> pd.DataFrame:
    """The lake's applied factors as per-share actions, in the layout of the Yahoo files (date, dividend, split).
    A dividend factor is 1 - dividend / the last close before the ex-date, so dividend = (1 - factor) x that close
    (rupees per share, as paid). A split or bonus factor is the new price / old, so split = 1 / factor (2.0 for a
    1:1 bonus or a 2-for-1 split)."""
    cols = {"date": pd.Series(dtype=object), "dividend": pd.Series(dtype=float), "split": pd.Series(dtype=float)}
    if factors.empty or px.empty:
        return pd.DataFrame(cols)
    p = px.sort_values("date")
    days = pd.to_datetime(p["date"]).to_numpy(dtype="datetime64[ns]")
    parts = []
    d = factors[factors["kind"] == "dividend"]
    if len(d):
        ex = pd.to_datetime(d["ex_date"])
        i = np.searchsorted(days, ex.to_numpy(dtype="datetime64[ns]"), side="left") - 1  # last session before
        prev = np.where(i >= 0, p["close"].to_numpy(dtype=float)[np.maximum(i, 0)], np.nan)
        parts.append(pd.DataFrame({"date": ex.dt.date.astype(str).to_numpy(),
                                   "dividend": (1 - d["factor"].to_numpy(dtype=float)) * prev, "split": 0.0}))
    sp = factors[factors["kind"].isin(["split", "bonus"]) & (factors["factor"] > 0)]
    if len(sp):
        parts.append(pd.DataFrame({"date": pd.to_datetime(sp["ex_date"]).dt.date.astype(str).to_numpy(), "dividend": 0.0,
                                   "split": 1 / sp["factor"].to_numpy(dtype=float)}))
    if not parts:
        return pd.DataFrame(cols)
    out = pd.concat(parts, ignore_index=True)
    out = out[(out["dividend"] > 0) | (out["split"] > 0)]
    return out.sort_values("date").reset_index(drop=True)


def run(root: Path, snapshot: Path | None = None, log=print) -> dict:
    S = Path(snapshot) if snapshot else latest_snapshot()
    root = Path(root)
    log(f"lake snapshot: {S}")
    co = pd.read_parquet(S / "company.parquet")
    smap = pd.read_parquet(S / "derived" / "security_map.parquet")
    lh = pd.read_parquet(S / "listing_history.parquet")
    fac = pd.read_parquet(S / "derived" / "factors.parquet")
    fac = fac[fac["apply"].astype(bool)]
    px = pd.read_parquet(S / "derived" / "prices.parquet",
                         columns=["symbol", "series", "date", "open", "high", "low", "close", "ttl_trd_qnty", "security_id"])
    px = px[(px["series"] == "EQ") & (px["close"] > 0)]
    px["date"] = pd.to_datetime(px["date"])
    # identity: security -> company (by ISIN / contiguity, as the lake linked it) and its latest NSE symbol
    last_sym = px.sort_values("date").groupby("security_id")["symbol"].last()
    first_day, last_day = px.groupby("security_id")["date"].min(), px.groupby("security_id")["date"].max()
    link = smap.dropna(subset=["company_id"]).drop_duplicates("security_id", keep="last").set_index("security_id")["company_id"]
    listed_now = set(lh.loc[lh["is_listed_now"].astype(bool) & (lh["series"] == "EQ"), "symbol"])
    cutoff = px["date"].max() - pd.Timedelta(days=30)
    co_by_id = co.set_index("company_id")
    groups = {}  # our symbol -> list of security ids (a company keeps its history across symbol changes)
    meta = {}
    for sid, sym in last_sym.items():
        cid = link.get(sid)
        row = co_by_id.loc[int(cid)] if cid is not None and not pd.isna(cid) and int(cid) in co_by_id.index else None
        alive = last_day[sid] >= cutoff and (sym in listed_now or row is not None)
        nse = row["nse_symbol"] if row is not None and isinstance(row["nse_symbol"], str) and row["nse_symbol"] else sym
        ours = f"{nse}.NS" if alive else f"IND:{sym}"
        groups.setdefault(ours, []).append(sid)
        if ours not in meta:
            meta[ours] = {"symbol": ours, "iso3": "IND", "exchange": "NSI", "exchange_name": "NSE (Scraper lake)",
                          "name": row["name"] if row is not None else sym, "currency": "INR",
                          "exit_date": None if alive else last_day[sid].date().isoformat(),
                          "source": "NSE bhavcopy (Scraper lake)",
                          "adjustment": "Lake corporate-action factors (dividends, splits, bonuses)", "adjusted": True,
                          "security_type": "Common", "listing_type": "primary",
                          "sector": SECTOR_MAP.get(row["sector"], "Unclassified") if row is not None else "Unclassified",
                          "industry": (row["industry"] or "Unclassified") if row is not None else "Unclassified",
                          "size": "Unknown size", "status": "Listed" if alive else "Delisted",
                          "company_id": int(cid) if row is not None else None, "isin": row["isin"] if row is not None else None}
    out_dir = price_path(root, "IND", "x").parent
    out_dir.mkdir(parents=True, exist_ok=True)
    by_sid = dict(tuple(px.groupby("security_id")))
    fac_by_sid = dict(tuple(fac.groupby("security_id")))
    empty_f = fac.iloc[0:0]
    written = with_div = 0
    act_dir = action_path(root, "IND", "x").parent
    act_dir.mkdir(parents=True, exist_ok=True)
    for old in act_dir.glob("*.parquet"):  # rebuilt in full from this snapshot
        old.unlink()
    for ours, sids in groups.items():
        parts = [by_sid[s] for s in sids if s in by_sid]
        p = pd.concat(parts).sort_values("date").drop_duplicates("date", keep="last")
        f = pd.concat([fac_by_sid.get(s, empty_f) for s in sids])
        adj = adjust(p, f)
        out = pd.DataFrame({"symbol": ours, "date": p["date"].dt.date.astype(str), "open": p["open"], "high": p["high"],
                            "low": p["low"], "close": p["close"], "adj_close": adj,
                            "volume": p["ttl_trd_qnty"].astype(float), "available_from": p["date"].dt.date.astype(str)})
        out[PRICE_COLS].to_parquet(price_path(root, "IND", ours), index=False)
        written += 1
        ca = corporate_actions(p, f)
        if len(ca):
            ca.insert(0, "symbol", ours)
            ca.to_parquet(action_path(root, "IND", ours), index=False)
            with_div += int((ca["dividend"] > 0).any())
    # today's market cap from the latest share count and close (for size buckets only, never for history)
    sh = pd.read_parquet(S / "shares_outstanding.parquet").sort_values("as_of").groupby("company_id")["shares"].last()
    comp = pd.DataFrame(meta.values())
    last_close = {k: by_sid[v[-1]]["close"].iat[-1] for k, v in groups.items() if v[-1] in by_sid}
    comp["market_cap"] = [sh.get(c) * last_close.get(s, np.nan) if c is not None and not pd.isna(c) and c in sh.index else np.nan
                          for s, c in zip(comp["symbol"], comp["company_id"])]
    from country_data.equity.classify import size_bucket
    from country_data.core.viewdata import Data
    inr = Data(root).per_usd("INR", "IND")
    rate = float(inr.dropna().iat[-1]) if inr is not None and len(inr.dropna()) else np.nan
    comp["market_cap_usd"] = comp["market_cap"] / rate
    comp["size"] = comp["market_cap_usd"].map(lambda v: size_bucket(v) if pd.notna(v) else "Unknown size")
    comp.to_parquet(companies_path(root), index=False)
    ex = equity_dir(root) / "exchange" / "IND"
    ex.mkdir(parents=True, exist_ok=True)
    met = pd.read_parquet(S / "metric.parquet")[["metric_id", "section", "name", "unit"]]
    ff = pd.read_parquet(S / "financial_fact.parquet", columns=["company_id", "basis", "metric_id", "period_type",
                                                                 "period_end", "value", "available_from"])
    ff.merge(met, on="metric_id", how="left").to_parquet(ex / "lake_fundamentals.parquet", index=False)
    for name in ("shares_outstanding", "shareholding", "earnings_dates"):
        pd.read_parquet(S / f"{name}.parquet").to_parquet(ex / f"{name}.parquet", index=False)
    # independent check: our adjusted daily returns vs the lake's Yahoo adjusted closes
    yf = pd.read_parquet(S / "yf_adj_close.parquet", columns=["symbol", "date", "adj_close"])
    yf["date"] = pd.to_datetime(yf["date"])
    sample = [s for s in comp.loc[comp["status"] == "Listed", "symbol"]][:400]
    rows = []
    for s in sample:
        ours = pd.read_parquet(price_path(root, "IND", s), columns=["date", "adj_close"])
        ours["date"] = pd.to_datetime(ours["date"])
        y = yf[yf["symbol"] == s[:-3]]
        m = ours.merge(y, on="date", suffixes=("", "_yf")).sort_values("date")
        if len(m) > 50:
            r1, r2 = m["adj_close"].pct_change(), m["adj_close_yf"].pct_change()
            rows.append(float(((r1 - r2).abs() < 0.005).mean()))
    match = float(np.mean(rows)) if rows else float("nan")
    log(f"India: {written:,} price files ({int((comp['status'] == 'Listed').sum()):,} listed, "
        f"{int((comp['status'] == 'Delisted').sum()):,} delisted, {with_div:,} with dividends); fundamentals {len(ff):,} facts; "
        f"daily returns within 0.5% of the lake's Yahoo adjusted closes on {match:.1%} of days ({len(rows)} stocks)")
    from country_data.equity import india_history  # the 1994-2010 NSE history goes back under the rewritten lake files
    if (root / "curated" / "equity" / "exchange" / "IND" / india_history.HISTORY).exists():
        india_history.splice(root, log=log)
    return {"files": written, "match": match}
