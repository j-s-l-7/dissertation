"""Company (equity) data for every market: security master and full daily price history.

Phase A (technical) uses Yahoo Finance.
- Universe: Yahoo's screener, by listing exchange, keeping equities with a positive market cap. The filter drops
  warrants, certificates and most funds (Taiwan 17,503 -> 1,107; Milan 31,154 -> 366; probed 2026-12-02).
- Prices: daily open, high, low, close (split-adjusted), adj_close (split- and dividend-adjusted) and volume,
  plus dividends and splits, for the longest history Yahoo has (most non-US names start around 2000).
- Yahoo rewrites past Close and Adj Close after every split or dividend, so each ticker's file is replaced
  whole on every fetch. Raw prices can be rebuilt from the stored dividends and splits.
- Minor units (GBp, ZAc, ILA) are converted to major units at storage, and dividends with them.

Survivorship: Yahoo lists only companies that trade today, so this universe is today's survivors. Every
universe build is kept as a dated vintage, so delistings are visible from now on. Sources that include delisted
companies (India lake, TWSE, KRX, Brazil CVM) come in the next phase.

Layout under data/curated/equity/:
  company.parquet                  latest universe, one row per Yahoo symbol
  universe/<YYYY-MM-DD>.parquet    every universe build, kept
  prices/<ISO3>/<symbol>.parquet   symbol, date, open, high, low, close, adj_close, volume, available_from
                                   (as the source sent them; read_prices corrects the proven errors)
  corrections.parquet              proven errors and their corrections (`jumps`, country_data/quality/jumps.py).
                                   Yahoo's own price repair (yfinance repair=True) was tried on 23 Dec 2026 and
                                   dropped: it also rewrites real moves (US days more than 5% off Nasdaq's own
                                   prices rose from 824 to 854 in 472 companies)
  actions/<ISO3>/<symbol>.parquet  symbol, date, dividend, split
"""
from __future__ import annotations

import json
import time
import uuid
import zlib
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

# Listing exchanges per market (Yahoo screener codes, probed 2026-12-02). Left out on purpose: US OTC (PNK),
# NYSE Arca (PCX, mostly ETPs), German regional floors (FRA, DUS, ...), the LSE international order book (IOB),
# Euronext's cross-venue USD lines (ENX) and Cboe Canada (NEO, mostly CDRs of US stocks).
# Not on Yahoo: Abu Dhabi (ADX), Hanoi (HNX). India comes from the Scraper lake, not from here.
EXCHANGES: dict[str, list[str]] = {
    "USA": ["NYQ", "NMS", "NGM", "NCM", "ASE"],
    "GBR": ["LSE"], "FRA": ["PAR"], "DEU": ["GER"], "NLD": ["AMS"], "ITA": ["MIL"], "IRL": ["ISE"],
    "JPN": ["JPX"], "CHE": ["EBS"], "HKG": ["HKG"], "CHN": ["SHH", "SHZ"], "CAN": ["TOR", "VAN", "CNQ"],
    "TWN": ["TAI", "TWO"], "BRA": ["SAO"], "AUS": ["ASX"], "KOR": ["KSC", "KOE"], "MEX": ["MEX"],
    "IDN": ["JKT"], "SGP": ["SES"], "SWE": ["STO"], "ISR": ["TLV"], "ZAF": ["JNB"], "SAU": ["SAU"],
    "ARE": ["DFM"], "VNM": ["VSE"],
}
LOCAL_CCY = {"USA": "USD", "GBR": "GBP", "FRA": "EUR", "DEU": "EUR", "NLD": "EUR", "ITA": "EUR", "IRL": "EUR",
             "JPN": "JPY", "CHE": "CHF", "HKG": "HKD", "CHN": "CNY", "CAN": "CAD", "TWN": "TWD", "BRA": "BRL",
             "AUS": "AUD", "KOR": "KRW", "MEX": "MXN", "IDN": "IDR", "SGP": "SGD", "SWE": "SEK", "ISR": "ILS",
             "ZAF": "ZAR", "SAU": "SAR", "ARE": "AED", "VNM": "VND"}


def _add_universe() -> None:
    from country_data.core.universe import markets, probes
    found = probes()
    for m in markets():
        ex = [e for e in m.get("yahoo_exchanges", []) if found.get(m["iso3"], {}).get(f"listings_{e}", 0) > 0]
        if ex:
            EXCHANGES.setdefault(m["iso3"], ex)
            LOCAL_CCY.setdefault(m["iso3"], m["currency"])


_add_universe()
MINOR_UNITS = {"GBp": ("GBP", 0.01), "GBX": ("GBP", 0.01), "ZAc": ("ZAR", 0.01), "ZAC": ("ZAR", 0.01),
               "ILA": ("ILS", 0.01)}
PRICE_COLS = ["open", "high", "low", "close", "adj_close"]
YAHOO_COLS = {"Open": "open", "High": "high", "Low": "low", "Close": "close", "Adj Close": "adj_close",
              "Volume": "volume", "Dividends": "dividend", "Stock Splits": "split"}


class RateLimited(Exception):
    pass


def equity_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "curated" / "equity"


def _safe(symbol: str) -> str:
    return symbol.replace("/", "_")


def price_path(data_dir: Path, iso3: str, symbol: str) -> Path:
    return equity_dir(data_dir) / "prices" / iso3 / f"{_safe(symbol)}.parquet"


# Rows Yahoo dates on days an exchange held no session are not trades (found 2026-12-04 with a weekday x year count
# of every market's price files). Tel Aviv traded Sunday-Thursday until 4 Jan 2026, and its earlier Friday rows
# (57,000 in 2000-2014, 99.6% zero volume, often on another price scale) corrupt month-end closes. Markets with a
# Monday-Friday week lose weekend rows (one zero-volume Saturday in HKG). ARE and SAU, whose weeks were or are
# Sunday-Thursday, are clean in Yahoo's data and left as they are.
NON_SESSION_FRIDAYS_UNTIL = {"ISR": "2026-01-05"}
OWN_WEEK = {"ARE", "SAU"}


def drop_non_sessions(prices: pd.DataFrame, iso3: str) -> pd.DataFrame:
    if iso3 in OWN_WEEK or prices.empty:
        return prices
    d = pd.to_datetime(prices["date"])
    wd = d.dt.dayofweek
    bad = wd >= 5
    if iso3 in NON_SESSION_FRIDAYS_UNTIL:
        bad |= (wd == 4) & (d < pd.Timestamp(NON_SESSION_FRIDAYS_UNTIL[iso3]))
    return prices[~bad.to_numpy()].reset_index(drop=True) if bad.any() else prices


def corrections_path(data_dir: Path) -> Path:
    return equity_dir(data_dir) / "corrections.parquet"


@lru_cache(maxsize=4)
def _corrections(path: str, mtime: float) -> dict[tuple[str, str], list]:
    out: dict[tuple[str, str], list] = {}
    for r in pd.read_parquet(path).itertuples(index=False):
        out.setdefault((r.iso3, r.symbol), []).append(r)
    return out


def corrections(data_dir: Path) -> dict[tuple[str, str], list]:
    """Proven price errors by company (written by `python -m country_data jumps`; country_data/quality/jumps.py)."""
    p = corrections_path(data_dir)
    return _corrections(str(p), p.stat().st_mtime) if p.exists() else {}


def read_stamp(data_dir: Path, iso3: str, symbol: str) -> float:
    """What a table built from read_prices was built from: the price file's time, shifted by a fingerprint of the
    company's corrections, so a company is rebuilt when either changes."""
    fixes = corrections(data_dir).get((iso3, symbol))
    mark = zlib.crc32(repr([(f.date, round(f.ratio, 6), f.action, f.factor, f.until) for f in fixes]).encode()) % 10**6 + 1 if fixes else 0
    return price_path(data_dir, iso3, symbol).stat().st_mtime + mark / 1000


def apply_corrections(p: pd.DataFrame, fixes: list) -> pd.DataFrame:
    """Correct proven errors in one price history. Each fix names the jump it removes (its two dates and its size) and
    is skipped when the stored history no longer shows that jump: the source has mended it since.
      scale   every price before `date` times `factor` (a split the source missed, or a change of unit)
      after   every price from `date` on times `factor` (today's prices are the ones in the wrong unit)
      window  prices from `date` until `until` times `factor` (a few days quoted in the wrong unit)
      drop    the rows from `date` until `until` (a price nobody traded at, or one a second source shows to be wrong)
    adj_only: exchange files keep the close as traded, so only adj_close is corrected there."""
    ref = "adj_close" if "adj_close" in p else "close" if "close" in p else None
    if ref is None or p.empty:
        return p
    day = p["date"].astype(str).str[:10].to_numpy()
    v = pd.to_numeric(p[ref], errors="coerce").to_numpy(dtype=float)
    factor, shares, keep, adj_only = np.ones(len(p)), np.ones(len(p)), np.ones(len(p), dtype=bool), False
    for f in fixes:
        i, j = np.flatnonzero(day == f.prev_date), np.flatnonzero(day == f.date)
        if not len(i) or not len(j) or not v[i[0]] > 0 or not v[j[0]] > 0 \
                or abs(np.log(v[j[0]] / v[i[0]] / f.ratio)) > 0.1 or (f.adj_only and ref != "adj_close"):
            continue
        adj_only |= bool(f.adj_only)
        if f.action == "scale":
            factor[day < f.date] *= f.factor
            shares[day < f.date] *= f.shares
        elif f.action == "after":
            factor[day >= f.date] *= f.factor
        else:
            span = (day >= f.date) & (day < f.until)
            if f.action == "drop":
                keep &= ~span
            else:
                factor[span] *= f.factor
    if (factor == 1).all() and keep.all():
        return p
    out = p.copy()
    for c in ["adj_close"] if adj_only else [c for c in PRICE_COLS if c in p]:
        out[c] = pd.to_numeric(p[c], errors="coerce").to_numpy(dtype=float) * factor
    if "volume" in p and not adj_only and (shares != 1).any():
        out["volume"] = pd.to_numeric(p["volume"], errors="coerce").to_numpy(dtype=float) * shares
    return out[keep].reset_index(drop=True)


def read_prices(data_dir: Path, iso3: str, symbol: str, columns: list[str] | None = None,
                corrected: bool = True) -> pd.DataFrame:
    """A stored daily price file without non-session rows and with proven errors corrected (the file itself keeps what
    the source sent). Use this, not read_parquet, wherever prices are read; corrected=False gives the source's prices."""
    cols = None if columns is None else list(dict.fromkeys(["date", *columns]))
    p = drop_non_sessions(pd.read_parquet(price_path(data_dir, iso3, symbol), columns=cols), iso3)
    fixes = corrections(data_dir).get((iso3, symbol)) if corrected else None
    return apply_corrections(p, fixes) if fixes else p


def action_path(data_dir: Path, iso3: str, symbol: str) -> Path:
    return equity_dir(data_dir) / "actions" / iso3 / f"{_safe(symbol)}.parquet"


def currency_of(quote_currency: str | None, iso3: str) -> tuple[str, float]:
    """(major currency, multiplier from quoted units). Saudi quotes come back without a currency."""
    if quote_currency in MINOR_UNITS:
        return MINOR_UNITS[quote_currency]
    return (quote_currency or LOCAL_CCY.get(iso3, "")), 1.0


# ---------------------------------------------------------------- universe

def screen_exchange(exchange: str, page: int = 250, pause: float = 0.4,
                    screen: Callable | None = None) -> tuple[list[dict], int]:
    import yfinance as yf
    eq = yf.EquityQuery
    screen = screen or yf.screen
    query = eq("and", [eq("eq", ["exchange", exchange]), eq("gt", ["intradaymarketcap", 0])])
    quotes, offset, total = [], 0, 0
    while True:
        r = screen(query, offset=offset, size=page)
        got = r.get("quotes") or []
        total = int(r.get("total") or 0)
        quotes += got
        offset += len(got)
        if not got or offset >= total:
            return quotes, total
        time.sleep(pause)


def universe_rows(iso3: str, exchange: str, quotes: list[dict], as_of: date) -> pd.DataFrame:
    rows = []
    for q in quotes:
        if q.get("quoteType") != "EQUITY":
            continue
        ccy, scale = currency_of(q.get("currency"), iso3)
        first = q.get("firstTradeDateMilliseconds")
        fin = q.get("financialCurrency")
        rows.append({
            "symbol": q["symbol"], "iso3": iso3, "exchange": exchange,
            "exchange_name": q.get("fullExchangeName"), "name": q.get("longName") or q.get("shortName"),
            "quote_currency": q.get("currency"), "currency": ccy, "price_scale": scale,
            "financial_currency": fin,
            # Cross-listed foreign companies (US stocks on the Mexican SIC, BDRs in Sao Paulo, Xetra lines)
            # usually report in their home currency. Flagged, not dropped: some domestic firms report in USD.
            "reports_in_foreign_ccy": bool(fin and fin != LOCAL_CCY.get(iso3)),
            "market_cap": q.get("marketCap"), "shares_outstanding": q.get("sharesOutstanding"),
            "first_trade_date": (pd.Timestamp(first, unit="ms").date() if first else None),
            "timezone": q.get("exchangeTimezoneName"), "universe_as_of": as_of,
        })
    return pd.DataFrame(rows)


def build_universe(data_dir: Path, countries: list[str], log: Callable = print,
                   screen: Callable | None = None, today: date | None = None) -> pd.DataFrame:
    today = today or date.today()
    parts, counts = [], []
    for iso3 in countries:
        for ex in EXCHANGES[iso3]:
            quotes, total = screen_exchange(ex, screen=screen)
            df = universe_rows(iso3, ex, quotes, today)
            parts.append(df)
            counts.append((iso3, ex, total, len(df)))
            log(f"{iso3} {ex:4s} screener total {total:6d}, stored {len(df):6d}")
    new = pd.concat(parts, ignore_index=True).drop_duplicates("symbol", keep="first")
    root = equity_dir(data_dir)
    (root / "universe").mkdir(parents=True, exist_ok=True)
    for path in (root / "company.parquet", root / "universe" / f"{today.isoformat()}.parquet"):
        if path.exists():  # a partial rebuild replaces only the countries it covered
            old = pd.read_parquet(path)
            new_all = pd.concat([old[~old["iso3"].isin(countries)], new], ignore_index=True)
        else:
            new_all = new
        new_all.to_parquet(path, index=False)
    return new


# ---------------------------------------------------------------- prices

def split_frames(symbol: str, df: pd.DataFrame, scale: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One ticker's Yahoo frame -> (prices, actions) in major currency units."""
    d = df.rename(columns=YAHOO_COLS)
    d = d[[c for c in YAHOO_COLS.values() if c in d.columns]]
    d = d.dropna(subset=[c for c in PRICE_COLS if c in d.columns], how="all")
    idx = pd.DatetimeIndex(d.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)  # exchange-local wall time, so the date is the trading date
    d.index = idx.normalize()
    d = d[~d.index.duplicated(keep="last")].sort_index()
    for c in PRICE_COLS + ["dividend"]:
        if c in d.columns:
            d[c] = d[c].astype("float64") * scale
    dates = d.index.date
    prices = pd.DataFrame({"symbol": symbol, "date": dates,
                           **{c: d[c].to_numpy() for c in PRICE_COLS if c in d.columns},
                           "volume": d["volume"].to_numpy() if "volume" in d.columns else pd.NA,
                           "available_from": dates})  # a close is public at the end of its own trading day
    act = d[[c for c in ("dividend", "split") if c in d.columns]].fillna(0.0)
    act = act[(act != 0).any(axis=1)] if len(act.columns) else act
    actions = pd.DataFrame({"symbol": symbol, "date": act.index.date,
                            "dividend": act.get("dividend", pd.Series(0.0, index=act.index)).to_numpy(),
                            "split": act.get("split", pd.Series(0.0, index=act.index)).to_numpy()})
    return prices, actions


# Local hour from which a market's daily bar is complete (Yahoo answers up to 15 minutes late). 18:00 is after every
# main session; only markets that close early and were fetched before 18:00 have their own hour.
BAR_FINAL_HOUR = {"KWT": 13.5, "QAT": 13.75, "VNM": 15.5, "THA": 16.92}
SHORTER_BY = 5  # days an answer may lack against the stored history: Yahoo drops single days, never years


def drop_unfinished(prices: pd.DataFrame, actions: pd.DataFrame, iso3: str, tz: str | None,
                    asked_at: datetime) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Without the bar of a day whose session was still open when Yahoo was asked (29 Dec 2026: 9,533 companies got
    a last day with part of its volume). `asked_at` carries a timezone; an unknown exchange timezone changes nothing."""
    if not isinstance(tz, str) or not tz:
        return prices, actions
    local = pd.Timestamp(asked_at).tz_convert(tz)
    if local.hour + local.minute / 60 >= BAR_FINAL_HOUR.get(iso3, 18):
        return prices, actions
    return prices[prices["date"] < local.date()], actions[actions["date"] < local.date()]


def shorter_than_stored(path: Path, prices: pd.DataFrame) -> str | None:
    """Why this answer must not replace the stored history, or None (29 Dec 2026: 74 companies came back with a few
    days instead of years). To accept a history that really became shorter, delete the stored file first."""
    if not path.exists():
        return None
    stored = pq.ParquetFile(path).metadata.num_rows
    return f"kept the stored {stored} days: Yahoo sent only {len(prices)}" if len(prices) < stored - SHORTER_BY else None


def yahoo_download(symbols: list[str]) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """Full history for a batch. yf.download drops failed tickers without raising, so callers compare the
    requested symbols with the ones returned."""
    import yfinance as yf
    from yfinance.exceptions import YFRateLimitError
    try:
        df = yf.download(symbols, period="max", auto_adjust=False, actions=True, group_by="ticker",
                         threads=8, progress=False)
    except YFRateLimitError as e:
        raise RateLimited(str(e)[:160]) from e
    errors = {k: str(v)[:160] for k, v in getattr(yf.shared, "_ERRORS", {}).items()}
    if any("Rate" in v and "limit" in v.lower() for v in errors.values()):
        raise RateLimited(next(v for v in errors.values() if "Rate" in v))
    # every symbol failing with 'NoneType' means no usable answer came back at all: throttling, or a bad connection
    # (23 Dec 2026: 62% packet loss, even AAPL failed). Back off instead of recording the whole batch as missing.
    if len(symbols) > 1 and len(errors) >= len(symbols) and all("NoneType" in v for v in errors.values()):
        raise RateLimited(f"all {len(symbols)} symbols of a batch failed with NoneType (throttled or connection down)")
    out = {}
    if df is None or df.empty:
        return out, errors
    if isinstance(df.columns, pd.MultiIndex):
        for sym in df.columns.get_level_values(0).unique():
            sub = df[sym].dropna(how="all")
            if len(sub):
                out[sym] = sub
    elif len(symbols) == 1:
        out[symbols[0]] = df.dropna(how="all")
    return out, errors


def missing_path(data_dir: Path) -> Path:
    return equity_dir(data_dir) / "missing.json"


def load_missing(data_dir: Path, today: date) -> dict[str, str]:
    """Symbols that failed today with an explicit Yahoo error (bad period, no data): skipped until tomorrow. A
    'NoneType' failure is no answer at all (throttling, a dropped connection), so those are asked for again."""
    p = missing_path(data_dir)
    if not p.exists():
        return {}
    m = json.loads(p.read_text())
    return {k: v["error"] for k, v in m.items() if v.get("date") == today.isoformat() and "NoneType" not in v["error"]}


def save_missing(data_dir: Path, new: dict[str, str], today: date) -> None:
    p = missing_path(data_dir)
    m = json.loads(p.read_text()) if p.exists() else {}
    m.update({k: {"date": today.isoformat(), "error": v} for k, v in new.items()})
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(m, indent=0))


def is_fresh(path: Path, today: date) -> bool:
    return path.exists() and datetime.fromtimestamp(path.stat().st_mtime).date() >= today


def _write(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(path)  # atomic: a killed run never leaves a half-written file


def fetch_order(data_dir: Path, universe: pd.DataFrame) -> pd.DataFrame:
    """Primary common stock first within each exchange, then other primary lines, then cross-listings and
    funds, so the useful universe finishes first. Without a classification, the universe order is kept."""
    path = equity_dir(data_dir) / "classification.parquet"
    if not path.exists():
        return universe
    c = pd.read_parquet(path, columns=["symbol", "security_type", "listing_type"])
    u = universe.merge(c, on="symbol", how="left")
    rank = ((u["listing_type"] != "primary").astype(int) * 2 + (u["security_type"] != "Common").astype(int))
    return u.assign(_rank=rank).sort_values(["_rank"], kind="stable").drop(columns=["_rank"])


def remaining(data_dir: Path, universe: pd.DataFrame, today: date | None = None) -> pd.Series:
    """Symbols per country not yet fetched today."""
    today = today or date.today()
    todo = [i for i, s in zip(universe["iso3"], universe["symbol"])
            if not is_fresh(price_path(data_dir, i, s), today)]
    return pd.Series(todo, dtype="object").value_counts()


def partition(counts: dict[str, int], n: int) -> list[list[str]]:
    """Greedy balance: biggest country to the lightest group."""
    groups: list[tuple[int, list[str]]] = [(0, []) for _ in range(n)]
    for iso3, k in sorted(counts.items(), key=lambda x: -x[1]):
        i = min(range(n), key=lambda j: groups[j][0])
        groups[i] = (groups[i][0] + k, groups[i][1] + [iso3])
    return [g for _, g in groups if g]


def fetch_prices(data_dir: Path, universe: pd.DataFrame, countries: list[str], batch: int = 50,
                 pause: float = 2.0, force: bool = False, download: Callable = yahoo_download,
                 log: Callable = print, today: date | None = None, max_backoffs: int = 4,
                 backoff_base: float = 60.0,
                 clock: Callable = lambda: datetime.now(timezone.utc)) -> dict:
    """Fetch every symbol of the given countries, batched by exchange so calendars line up. Symbols already
    fetched today are skipped, so a killed run resumes where it stopped. A day still trading is not stored, and an
    answer much shorter than the stored history is refused and listed as missing."""
    today = today or date.today()
    run = {"run_id": f"{datetime.now():%Y%m%d-%H%M%S}-equity-prices-{uuid.uuid4().hex[:6]}",
           "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "countries": countries, "requested": 0, "skipped_fresh": 0, "stored": 0, "rows": 0, "missing": {}}
    stopped = None
    dead = {} if force else load_missing(data_dir, today)
    run["skipped_dead"] = 0
    for iso3 in countries:
        u = universe[universe["iso3"] == iso3]
        for ex, g in u.groupby("exchange", sort=False):
            scale = dict(zip(g["symbol"], g["price_scale"]))
            zone = dict(zip(g["symbol"], g["timezone"])) if "timezone" in g else {}
            todo = [s for s in g["symbol"] if force or not is_fresh(price_path(data_dir, iso3, s), today)]
            run["requested"] += len(g)
            run["skipped_fresh"] += len(g) - len(todo)
            run["skipped_dead"] += sum(s in dead for s in todo)
            todo = [s for s in todo if s not in dead]
            for i in range(0, len(todo), batch):
                chunk = todo[i:i + batch]
                got, errors, backoff, stored_now = {}, {}, 0, set()
                asked_at = clock()  # before the download: a session that closes meanwhile still counts as open
                for attempt in range(2):  # second pass retries only the symbols the first one dropped
                    ask = [s for s in chunk if s not in got]
                    if not ask:
                        break
                    while True:
                        try:
                            g2, e2 = download(ask)
                            # Yahoo also throttles silently: a whole batch of listed symbols comes back empty
                            # with no error (seen 2026-12-02). Only the first, full-batch attempt is judged.
                            # ...unless Yahoo named a reason for most of them (dead lines, rights, bad period)
                            if attempt == 0 and not g2 and len(ask) >= 5 and len(e2) < len(ask) / 2:
                                raise RateLimited(f"empty batch of {len(ask)} symbols (silent throttling)")
                            break
                        except RateLimited as e:
                            backoff += 1
                            if backoff > max_backoffs:
                                stopped = f"rate limited at {iso3} {ex}: {e}"
                                break
                            wait = backoff_base * 2 ** (backoff - 1)
                            log(f"  rate limited; waiting {wait}s")
                            time.sleep(wait)
                    if stopped:
                        break
                    got.update(g2)
                    errors.update(e2)
                    if attempt == 0 and len(got) < len(chunk):
                        time.sleep(pause)
                if stopped:
                    break
                for sym, frame in got.items():
                    if sym not in scale:
                        continue
                    prices, actions = split_frames(sym, frame, scale[sym])
                    prices, actions = drop_unfinished(prices, actions, iso3, zone.get(sym), asked_at)
                    if prices.empty:
                        continue
                    refused = shorter_than_stored(price_path(data_dir, iso3, sym), prices)
                    if refused:
                        errors[sym] = refused
                        continue
                    _write(price_path(data_dir, iso3, sym), prices)
                    _write(action_path(data_dir, iso3, sym), actions)
                    run["stored"] += 1
                    run["rows"] += len(prices)
                    stored_now.add(sym)
                for sym in chunk:
                    if sym not in stored_now:
                        run["missing"][sym] = errors.get(sym, "no rows returned")
                explained = {s: errors[s] for s in chunk if s not in stored_now and s in errors}
                if explained:
                    save_missing(data_dir, explained, today)
                done = min(i + batch, len(todo))
                log(f"{iso3} {ex} {done}/{len(todo)} fetched; stored {run['stored']}, missing {len(run['missing'])}")
                time.sleep(pause)
            if stopped:
                break
        if stopped:
            break
    run["stopped"] = stopped
    run["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    mdir = Path(data_dir) / "manifests"
    mdir.mkdir(parents=True, exist_ok=True)
    (mdir / f"{run['run_id']}.json").write_text(json.dumps(run, indent=1, default=str))
    return run


def load_universe(data_dir: Path) -> pd.DataFrame:
    path = equity_dir(data_dir) / "company.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: run `python -m country_data equity universe` first")
    return pd.read_parquet(path)


def status(data_dir: Path) -> pd.DataFrame:
    u = load_universe(data_dir)
    rows = []
    for iso3, g in u.groupby("iso3", sort=False):
        files = list((equity_dir(data_dir) / "prices" / iso3).glob("*.parquet"))
        rows.append({"iso3": iso3, "companies": len(g), "with_prices": len(files),
                     "foreign_ccy_flagged": int(g["reports_in_foreign_ccy"].sum())})
    return pd.DataFrame(rows)
