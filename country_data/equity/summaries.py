"""Server-side summary tables for the company data, so the viewer never loads raw price panels.

  equity/company_stats.parquet          one row per symbol: history, returns, risk, liquidity, data-quality flags
  equity/monthly/<ISO3>.parquet         month-end close and monthly return in local currency, USD and INR
  equity/country_sector.parquet         country x sector x month: company count, equal-weight and median return
  equity/coverage.parquet               per market: listed, primary common, with prices, rows, earliest date

Rules that keep the tables honest:
- No look-ahead weights. There is no historical share count, so weighting history by today's market cap would
  use future information. Aggregates are equal-weight and median only.
- Survivorship. Yahoo lists today's companies only. Delisted companies from the exchange sources (see delisted.py:
  China, Taiwan adjusted; Brazil raw) are added, and each market gets two "All sectors" rows: with them and with
  today's survivors only, so the bias is visible. Raw (unadjusted) prices never enter an aggregate. The official
  indices (stages 1-2) stay the benchmark.
- Glitches are flagged, not edited. A daily move above 50% alone is not a glitch (small caps do that), but one
  that returns to within 20% of the prior price inside 5 trading days is (bad tick or unadjusted split;
  43% of a 2026-12-02 sample of big movers, mostly nano and micro caps). Mostly zero-volume trading and
  stale prices are flagged too. Flagged companies stay in the stats but are left out of the aggregates.
- Placeholder prices. Yahoo sometimes carries a flat zero-volume price before a stock's first trade (3591.TW sat at
  0.005 until it listed at 66 in October 2007). A leading zero-volume run is dropped when the first traded price is
  more than 10x away from it. A month-end rise above 10x is then flagged (`extreme_months`); falls are not, because
  real collapses look like that and leaving them out would bias the aggregates up.
- Incremental: a symbol is recomputed only when its price file is newer than the stats row built from it.
"""
from __future__ import annotations

import math
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import action_path, equity_dir, price_path, read_prices, read_stamp

JUMP = 0.5            # a daily adjusted move above 50% is flagged
ZERO_VOL_SHARE = 0.5  # more than half of the last 3 years with zero volume is flagged
STALE_DAYS = 10
REVERT_DAYS, REVERT_BAND = 5, 0.2
STATS_VERSION = 3  # bump when symbol_stats changes, so every row is recomputed
PLACEHOLDER_RATIO = 10.0  # leading zero-volume prices this far from the first trade are placeholders
EXTREME_MONTH = 10.0      # a month-end adjusted close more than 10x the previous one is flagged
YEARS = {"1y": 1, "3y": 3, "5y": 5, "10y": 10}


def _ann(r: float, years: float) -> float:
    return (1 + r) ** (1 / years) - 1 if years > 0 and r > -1 else float("nan")


def spikes(adj: np.ndarray) -> int:
    """Daily moves above JUMP that come back to within REVERT_BAND of the prior price within REVERT_DAYS."""
    r = adj[1:] / adj[:-1] - 1
    n = 0
    for i in np.where(np.abs(r) > JUMP)[0]:
        after = adj[i + 2:i + 2 + REVERT_DAYS]
        if len(after) and np.any(np.abs(after / adj[i] - 1) < REVERT_BAND):
            n += 1
    return n


def trim_placeholder(prices: pd.DataFrame) -> pd.DataFrame:
    """Drop a leading run of zero-volume rows whose price is more than PLACEHOLDER_RATIO away from the first
    traded price (Yahoo's pre-listing placeholder)."""
    p = prices.sort_values("date").reset_index(drop=True)
    vol = pd.to_numeric(p["volume"], errors="coerce").fillna(0).to_numpy()
    traded = np.flatnonzero(vol > 0)
    if not len(traded) or traded[0] == 0:
        return p
    i = int(traded[0])
    before, first = float(p["adj_close"].iat[i - 1]), float(p["adj_close"].iat[i])
    if before > 0 and first > 0 and max(first / before, before / first) > PLACEHOLDER_RATIO:
        return p.iloc[i:].reset_index(drop=True)
    return p


def extreme_months(adj: pd.Series) -> int:
    """Month-end adjusted closes more than EXTREME_MONTH times the previous month-end (adj indexed by date)."""
    m = adj.groupby(adj.index.to_period("M")).last()
    return int((m / m.shift() > EXTREME_MONTH).sum())


def symbol_stats(prices: pd.DataFrame, actions: pd.DataFrame | None, usd_rate: float | None,
                 today: date, listed: bool = True) -> dict:
    """Metrics for one company from its stored daily prices (major currency units)."""
    p = prices.sort_values("date")
    d = pd.to_datetime(p["date"])
    adj = p["adj_close"].astype(float).where(lambda x: x > 0)
    last_date = d.iat[-1]
    out: dict = {"first_date": d.iat[0].date(), "last_date": last_date.date(), "n_days": int(len(p)),
                 "last_close": float(p["close"].iat[-1])}
    s = pd.Series(adj.to_numpy(), index=d).dropna()
    for k, y in YEARS.items():
        start = last_date - pd.DateOffset(years=y)
        before = s[s.index <= start]
        if len(before) and before.index[-1] >= start - pd.Timedelta(days=10):
            r = s.iat[-1] / before.iat[-1] - 1
            out[f"ret_{k}"] = float(r if y == 1 else _ann(r, y))
        else:
            out[f"ret_{k}"] = float("nan")
    span = (s.index[-1] - s.index[0]).days / 365.25 if len(s) > 1 else 0
    out["ret_full_ann"] = float(_ann(s.iat[-1] / s.iat[0] - 1, span)) if span >= 1 else float("nan")
    lr = np.log(s).diff().dropna()
    out["vol_1y"] = float(lr[lr.index > last_date - pd.DateOffset(years=1)].std() * math.sqrt(252))
    out["vol_5y"] = float(lr[lr.index > last_date - pd.DateOffset(years=5)].std() * math.sqrt(252))
    out["max_drawdown"] = float((s / s.cummax() - 1).min()) if len(s) else float("nan")
    daily = s.pct_change().dropna()
    out["jumps_50"] = int((daily.abs() > JUMP).sum())
    out["spikes"] = spikes(s.to_numpy())
    out["extreme_months"] = extreme_months(s) if len(s) else 0
    recent = p[d > last_date - pd.DateOffset(years=3)]
    vol = pd.to_numeric(recent["volume"], errors="coerce")
    out["zero_volume_share"] = float((vol.fillna(0) == 0).mean()) if len(recent) else float("nan")
    tail = p[d > last_date - pd.DateOffset(months=3)]
    tv = (tail["close"].astype(float) * pd.to_numeric(tail["volume"], errors="coerce")).median()
    out["traded_value_3m_usd"] = float(tv * usd_rate) if usd_rate and pd.notna(tv) else float("nan")
    div = 0.0
    if actions is not None and len(actions):
        a = actions[pd.to_datetime(actions["date"]) > last_date - pd.DateOffset(years=1)]
        div = float(a["dividend"].sum())
    out["div_yield_ttm"] = div / out["last_close"] if out["last_close"] > 0 else float("nan")
    # a delisted company's prices end at its exit by design: stale only applies to companies still listed
    out["stale"] = bool(listed and (pd.Timestamp(today) - last_date).days > STALE_DAYS)
    out["quality_flag"] = bool(out["spikes"] > 0 or out["extreme_months"] > 0
                               or out["zero_volume_share"] > ZERO_VOL_SHARE or out["stale"])
    return out


def monthly(prices: pd.DataFrame, symbol: str, inr: pd.Series | None, usd: pd.Series | None) -> pd.DataFrame:
    """Month-end close and returns. FX is the last value on or before each month-end close (no look-ahead)."""
    p = prices[["date", "adj_close"]].dropna()
    p = p[p["adj_close"] > 0]
    if p.empty:
        return pd.DataFrame()
    p = p.assign(date=pd.to_datetime(p["date"]).astype("datetime64[ns]")).sort_values("date")
    m = p.groupby(p["date"].dt.to_period("M")).tail(1)
    out = pd.DataFrame({"symbol": symbol, "month": m["date"].dt.to_period("M").dt.to_timestamp(how="end").dt.normalize(),
                        "available_from": m["date"].dt.date, "close": m["adj_close"].to_numpy()})
    out["ret_local"] = out["close"].pct_change()
    for name, fx in (("usd", usd), ("inr", inr)):
        if fx is None or fx.empty:
            out[f"ret_{name}"] = np.nan
            continue
        f = fx.sort_index()
        f.index = pd.DatetimeIndex(f.index).as_unit("ns")
        al = pd.merge_asof(m[["date"]].reset_index(drop=True), f.rename("fx").to_frame(), left_on="date",
                           right_index=True, direction="backward", tolerance=pd.Timedelta(days=40))
        out[f"ret_{name}"] = (out["close"].to_numpy() * al["fx"].to_numpy())
        out[f"ret_{name}"] = out[f"ret_{name}"].pct_change(fill_method=None)
    return out.reset_index(drop=True)


def _country(args) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Stats rows and the monthly panel for one market, recomputing only symbols with newer price files."""
    root, iso3, universe, old_stats, usd_rates, today = args
    from country_data.core.viewdata import Data
    old_stats = old_stats[old_stats["symbol"].isin(universe["symbol"])] if len(old_stats) else old_stats
    data = Data(Path(root))
    mdir = equity_dir(root) / "monthly"
    old_monthly = pd.read_parquet(mdir / f"{iso3}.parquet") if (mdir / f"{iso3}.parquet").exists() else None
    if len(old_stats) and "stats_version" in old_stats:
        current = old_stats[old_stats["stats_version"] == STATS_VERSION]
    else:
        current = old_stats.iloc[0:0]  # stats from an older version (or none): recompute every symbol
    built = dict(zip(current["symbol"], current["built_from_mtime"])) if len(current) else {}
    rows, panels, changed = [], [], set()
    for sym, ccy, listed in zip(universe["symbol"], universe["currency"], universe["listed"]):
        path = price_path(root, iso3, sym)
        if not path.exists():
            continue
        mtime = read_stamp(root, iso3, sym)
        if built.get(sym) == mtime:
            continue
        changed.add(sym)
        prices = read_prices(root, iso3, sym)
        if prices.empty:
            continue
        prices = trim_placeholder(prices)
        ap = action_path(root, iso3, sym)
        actions = pd.read_parquet(ap) if ap.exists() else None
        r = symbol_stats(prices, actions, usd_rates.get(ccy), today, listed=bool(listed))
        rows.append({"symbol": sym, "iso3": iso3, "built_from_mtime": mtime, "stats_version": STATS_VERSION, **r})
        inr = data.inr_per_unit(ccy, iso3)
        per_usd = data.per_usd(ccy, iso3) if ccy != "USD" else None
        usd = (1 / per_usd) if per_usd is not None else (pd.Series(1.0, index=inr.index) if ccy == "USD" and inr is not None else None)
        panels.append(monthly(prices, sym, inr, usd))
    new_stats = pd.DataFrame(rows)
    keep = old_stats[~old_stats["symbol"].isin(changed)] if len(old_stats) else old_stats
    stats = pd.concat([keep, new_stats], ignore_index=True) if len(new_stats) else keep
    if not changed and not (old_monthly is not None and set(old_monthly["symbol"]) - set(universe["symbol"])):
        return stats, None
    gone = set(old_monthly["symbol"]) - set(universe["symbol"]) if old_monthly is not None else set()
    parts = [old_monthly[~old_monthly["symbol"].isin(changed | gone)]] if old_monthly is not None else []
    parts += [x for x in panels if len(x)]
    panel = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    mdir.mkdir(parents=True, exist_ok=True)
    panel.to_parquet(mdir / f"{iso3}.parquet", index=False)
    return stats, panel


ALL_WITH_DELISTED, ALL_LISTED = "All sectors (incl. delisted)", "All sectors (listed today)"


def country_sector(root: Path, stats: pd.DataFrame, cls: pd.DataFrame) -> pd.DataFrame:
    """Equal-weight and median monthly returns of primary common stock, by market and sector, plus two "All sectors"
    rows per market (with and without delisted companies). No market-cap weights: there is no historical share
    count, so today's caps would leak future information. Unadjusted (raw exchange) prices are left out."""
    ok = cls[(cls["listing_type"] == "primary") & (cls["security_type"] == "Common") & cls["adjusted"].astype(bool)]
    ok = ok.merge(stats[["symbol", "quality_flag"]], on="symbol")
    ok = ok[~ok["quality_flag"].astype(bool)][["symbol", "sector", "status"]]
    out = []
    for f in sorted((equity_dir(root) / "monthly").glob("*.parquet")):
        m = pd.read_parquet(f).merge(ok, on="symbol").dropna(subset=["ret_local"])
        if m.empty:
            continue
        listed = m[m["status"] == "Listed"]
        groups = [listed, listed.assign(sector=ALL_LISTED)]  # sectors: delisted companies have no sector
        if (m["status"] == "Delisted").any():  # only where adjusted delisted companies exist (China, Taiwan)
            groups.append(m.assign(sector=ALL_WITH_DELISTED))
        for part in groups:
            if part.empty:
                continue
            g = part.groupby(["sector", "month"])
            agg = g.agg(n=("ret_local", "size"), ew_ret_local=("ret_local", "mean"),
                        median_ret_local=("ret_local", "median"), ew_ret_inr=("ret_inr", "mean"),
                        median_ret_inr=("ret_inr", "median")).reset_index()
            out.append(agg.assign(iso3=f.stem))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def coverage(root: Path, cls: pd.DataFrame, stats: pd.DataFrame) -> pd.DataFrame:
    from country_data.equity.delisted import us_exits
    gone = cls[cls["status"] == "Delisted"].merge(stats[["symbol", "n_days"]], on="symbol", how="left")
    gone = gone[gone["n_days"].notna()].groupby("iso3").agg(
        delisted_with_prices=("symbol", "size"), delisted_adjusted=("adjusted", "sum"))
    cls = cls[cls["status"] == "Listed"]
    c = cls.merge(stats[["symbol", "first_date", "n_days"]], on="symbol", how="left")
    c["first_date"] = pd.to_datetime(c["first_date"])  # NaT where no prices yet
    pc = (c["listing_type"] == "primary") & (c["security_type"] == "Common")
    g = c.assign(pc=pc, has=c["n_days"].notna(), pc_has=pc & c["n_days"].notna()).groupby("iso3")
    out = pd.DataFrame({
        "listed": g.size(), "primary_common": g["pc"].sum(), "with_prices": g["has"].sum(),
        "primary_common_with_prices": g["pc_has"].sum(),
        "daily_rows": g.apply(lambda x: int(x.loc[x["pc"], "n_days"].fillna(0).sum())),
        "earliest": g["first_date"].min().dt.date,
        "median_first_year": g.apply(lambda x: x.loc[x["pc"], "first_date"].dt.year.median()),
    }).reset_index()
    out = out.merge(gone.reset_index(), on="iso3", how="left")
    exits = us_exits(root)
    out["known_exits_no_prices"] = out["iso3"].map({"USA": len(exits)}).astype("Int64")
    for col in ("delisted_with_prices", "delisted_adjusted"):
        out[col] = out[col].fillna(0).astype(int)
    return out.sort_values("primary_common", ascending=False)


def universe(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Yahoo's listed companies plus the companies from the exchange sources (delisted ones, and whole markets from
    exchange_eod and the India lake): (symbol, iso3, currency, listed, source; source is empty for Yahoo) and the
    classification with `status` (Listed/Delisted) and `adjusted`."""
    from country_data.equity.delisted import load
    d = equity_dir(root)
    u = pd.read_parquet(d / "company.parquet")[["symbol", "iso3", "currency"]].assign(listed=True, source=None)
    cls = pd.read_parquet(d / "classification.parquet").assign(status="Listed", adjusted=True)
    from country_data.equity.india_lake import load as load_india
    x = pd.concat([load(root), load_india(root)], ignore_index=True)
    if len(x):
        listed = x["status"].eq("Listed").to_numpy()
        u = pd.concat([u, x[["symbol", "iso3", "currency", "source"]].assign(listed=listed)], ignore_index=True)
        rule = np.where(listed, "exchange source (listed)", "exchange source (delisted)")
        xc = x.assign(primary_symbol=x["symbol"], listing_rule=rule, market_cap_usd=np.nan,
                      fx_date=None)[[c for c in cls.columns if c in x.columns or c in ("primary_symbol", "listing_rule",
                                                                                     "market_cap_usd", "fx_date")]]
        cls = pd.concat([cls, xc], ignore_index=True)
    return u, cls


def exchange_stale(stats: pd.DataFrame, u: pd.DataFrame) -> pd.DataFrame:
    """Stale and quality flags of the exchange-source companies. Those sources are refreshed on their own schedule
    (the India lake snapshot, exchange end-of-day files), so a listed company there is stale when its last price is
    more than STALE_DAYS before the newest price of the same source and market, not before today: a company that
    stopped trading is caught, a snapshot that is a few weeks old does not flag its whole market."""
    x = u[u["source"].notna()].set_index("symbol")
    on = stats["symbol"].isin(x.index)
    if not on.any():
        return stats
    st = stats.loc[on]
    last = pd.to_datetime(st["last_date"])
    newest = last.groupby([st["iso3"], st["symbol"].map(x["source"])]).transform("max")
    stale = st["symbol"].map(x["listed"]).astype(bool) & ((newest - last).dt.days > STALE_DAYS)
    stats.loc[on, "stale"] = stale.to_numpy()
    stats.loc[on, "quality_flag"] = ((st["spikes"] > 0) | (st["extreme_months"] > 0)
                                     | (st["zero_volume_share"] > ZERO_VOL_SHARE) | stale).to_numpy()
    return stats


def build(root: Path, countries: list[str] | None = None, processes: int = 4, today: date | None = None,
          log=print, force: bool = False) -> dict:
    """`force`: recompute every symbol of the given countries (after a change in how prices are read)."""
    from country_data.equity.classify import usd_per_unit
    root, today = Path(root), today or date.today()
    d = equity_dir(root)
    u, cls = universe(root)
    stats_path = d / "company_stats.parquet"
    old = pd.read_parquet(stats_path) if stats_path.exists() else pd.DataFrame(columns=["symbol", "iso3", "built_from_mtime"])
    rates, _ = usd_per_unit(root, today)
    countries = countries or sorted(u["iso3"].unique())
    jobs = [(str(root), c, u[u["iso3"] == c][["symbol", "currency", "listed"]], old.iloc[0:0] if force else old[old["iso3"] == c], rates, today)
            for c in countries]
    parts = []
    with ProcessPoolExecutor(max_workers=max(1, min(processes, os.cpu_count() or 1))) as ex:
        for (stats, panel), c in zip(ex.map(_country, jobs), countries):
            parts.append(stats)
            log(f"{c}: {len(stats)} companies with stats" + ("" if panel is None else f", monthly rows {len(panel)}"))
    stats = pd.concat([old[~old["iso3"].isin(countries)], *parts], ignore_index=True)
    for col in ("quality_flag", "stale"):  # concat with the empty starting table leaves object dtype
        stats[col] = stats[col].astype("boolean").fillna(False).astype(bool)
    stats = exchange_stale(stats, u)
    stats.to_parquet(stats_path, index=False)
    cs = country_sector(root, stats, cls)
    cs.to_parquet(d / "country_sector.parquet", index=False)
    cov = coverage(root, cls, stats)
    cov.to_parquet(d / "coverage.parquet", index=False)
    return {"stats": len(stats), "country_sector_rows": len(cs), "coverage": cov}
