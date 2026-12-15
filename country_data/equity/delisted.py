"""Delisted companies from the exchange sources, added beside the Yahoo universe (the survivorship fix).

  python -m country_data equity delisted

Yahoo lists only companies that trade today, so any history built from it alone leaves out every company that
failed, merged or went private. This module turns the exchange files already on disk into the same price-file
layout as Yahoo, under their own symbols ("<ISO3>:<exchange code>", so a reused code never collides with a live
Yahoo symbol and the Yahoo fetch never asks for them).

Adjustment per source (all three are checked against Yahoo where both cover a stock: see `check`):
  CHN  BaoStock  `preclose` is the exchange's previous close after ex-rights, so close / preclose is the day's
                 return with dividends and splits taken out of the price jump.
  TWN  FinMind   `spread` is the change from the exchange's reference price, so close / (close - spread) is the
                 same thing. Codes only in the TWSE day files (no spread) stay unadjusted.
  BRA  B3        COTAHIST has no reference price and no corporate actions: raw prices only, from 1 July 1994 (the
                 real; earlier prices are in hyperinflation-era currencies). Unadjusted companies are listed with
                 their prices but kept out of every return aggregate.
USA delistings (SEC Forms 25 and 15) have dates but no prices: they are counted in the coverage table only.

Missing on purpose: the delisting return itself (the cash paid in a takeover, or the loss in a bankruptcy after the
last trade). The last month of a delisted company ends at its last trade.

Writes equity/exchange_companies.parquet and equity/prices/<ISO3>/<ISO3>:<code>.parquet.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir, price_path, read_prices

PRICE_COLS = ["symbol", "date", "open", "high", "low", "close", "adj_close", "volume", "available_from"]
REAL_START = date(1994, 7, 1)
ADJ_EXCHANGE = "Exchange reference prices (dividends and splits)"
ADJ_NONE = "Unadjusted raw prices (kept out of aggregates)"


def companies_path(root: Path) -> Path:
    return equity_dir(root) / "exchange_companies.parquet"


def load(root: Path) -> pd.DataFrame:
    """Companies whose prices come from exchange files: delisted ones here, plus whole markets from exchange_eod."""
    from country_data.equity.exchange_eod import load as eod
    p = companies_path(root)
    parts = [pd.read_parquet(p) if p.exists() else pd.DataFrame(), eod(root)]
    parts = [x for x in parts if len(x)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def chain(close: np.ndarray, ref_prev: np.ndarray) -> np.ndarray:
    """Adjusted closes from each day's close and the exchange's reference for the previous close. The last adjusted
    close equals the last close (Yahoo's convention). A missing or non-positive reference counts as no change."""
    close = np.asarray(close, dtype=float)
    ref = np.asarray(ref_prev, dtype=float)
    gross = np.where((ref > 0) & np.isfinite(ref), close / np.where(ref > 0, ref, 1.0), 1.0)
    gross[0] = 1.0
    idx = np.cumprod(gross)
    return idx * close[-1] / idx[-1]


def _frame(symbol: str, df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values("date").reset_index(drop=True)
    df["symbol"] = symbol
    df["available_from"] = df["date"]
    return df[PRICE_COLS]


def _roc(s: str | None) -> str | None:
    """'094/07/05' (Republic of China calendar) -> '2005-07-05'."""
    m = re.fullmatch(r"\s*(\d{2,3})/(\d{2})/(\d{2})\s*", s or "")
    return f"{int(m[1]) + 1911}-{m[2]}-{m[3]}" if m else None


# ---------------------------------------------------------------- China: BaoStock

def _yahoo_chn(code: str) -> str:
    ex, n = code.split(".")
    return n + {"sh": ".SS", "sz": ".SZ", "bj": ".BJ"}[ex]


def chn_currency(code: str) -> str:
    """B shares trade in foreign currency: Shanghai 900xxx in USD, Shenzhen 200xxx in HKD."""
    n = code.split(".")[1]
    return "USD" if n.startswith("900") else "HKD" if n.startswith("200") else "CNY"


def chn_prices(path: Path, symbol: str) -> pd.DataFrame:
    d = pd.read_parquet(path)
    d = d[(d["tradestatus"].astype(str) == "1") & (d["close"] > 0)].sort_values("date")
    if d.empty:
        return d
    out = d[["date", "open", "high", "low", "close", "volume"]].copy()
    out["adj_close"] = chain(d["close"].to_numpy(), d["preclose"].to_numpy())
    return _frame(symbol, out)


def chn(root: Path, have: set[str]) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    ex = equity_dir(root) / "exchange" / "CHN"
    listing = pd.read_parquet(ex / "listing.parquet")
    rows, prices = [], {}
    for r in listing[listing["delisted"]].itertuples():
        path = ex / "daily" / f"{r.code}.parquet"
        if not path.exists() or _yahoo_chn(r.code) in have:
            continue
        sym = f"CHN:{r.code}"
        p = chn_prices(path, sym)
        if p.empty:
            continue
        prices[sym] = p
        n = r.code.split(".")[1]
        rows.append({"symbol": sym, "iso3": "CHN", "exchange": {"sh": "SHH", "sz": "SHZ", "bj": "BJS"}[r.code[:2]],
                     "exchange_name": {"sh": "Shanghai", "sz": "Shenzhen", "bj": "Beijing"}[r.code[:2]],
                     "name": r.name, "currency": chn_currency(r.code), "exit_date": r.out_date or None,
                     "source": "BaoStock", "adjustment": ADJ_EXCHANGE, "adjusted": True,
                     "security_type": "B share" if n.startswith(("900", "200")) else "Common"})
    return rows, prices


# ---------------------------------------------------------------- Taiwan: TWSE day files + TWSE event prices

def _twse_codes(root: Path) -> pd.DataFrame:
    """Every common-stock row (4-digit code) in the TWSE day files."""
    parts = []
    for f in sorted((equity_dir(root) / "exchange" / "TWN" / "daily").glob("*.parquet")):
        d = pd.read_parquet(f)
        if len(d):
            parts.append(d[d["code"].str.fullmatch(r"[1-9]\d{3}")])
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["code", "date", "name", "close"])
    return df.assign(date=df["date"].astype(str))


def twse_events(root: Path) -> pd.DataFrame:
    p = equity_dir(root) / "exchange" / "TWN" / "events.parquet"
    if not p.exists():
        return pd.DataFrame(columns=["code", "date", "ref_price"])
    e = pd.read_parquet(p)
    return e.dropna(subset=["ref_price"]).drop_duplicates(["code", "date"])[["code", "date", "ref_price"]]


def twse_prices(rows: pd.DataFrame, events: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """One code's TWSE day rows, adjusted with TWSE's own reference price on each ex-rights, ex-dividend or
    capital-reduction date (TWT49U, TWTAUU); on other days the reference is the previous close."""
    g = rows[rows["close"] > 0].sort_values("date")
    if g.empty:
        return g
    ref = g["close"].shift()
    ev = dict(zip(events["date"], events["ref_price"]))
    on_event = g["date"].map(ev)
    ref = on_event.where(on_event.notna(), ref)
    out = g[["date", "open", "high", "low", "close"]].assign(volume=g["volume"].astype(float))
    out["adj_close"] = chain(g["close"].to_numpy(), ref.to_numpy())
    return _frame(symbol, out)


def twn(root: Path, have: set[str], twse: pd.DataFrame | None = None) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    """Codes that stopped trading in the TWSE day files (2004+), adjusted with TWSE event prices. FinMind's history
    is used only for codes missing from the TWSE files, and stays unadjusted: its `spread` is just close minus the
    previous close for most stocks (checked 2026-12-03), so it carries no ex-dividend information."""
    ex = equity_dir(root) / "exchange" / "TWN"
    twse = _twse_codes(root) if twse is None else twse
    events = twse_events(root)
    names = twse.sort_values("date").groupby("code")["name"].last().to_dict()
    listed = pd.read_parquet(ex / "delisted.parquet") if (ex / "delisted.parquet").exists() else pd.DataFrame()
    exit_of = {c: _roc(d) for c, d in zip(listed.get("Code", []), listed.get("DelistingDate", []))}
    names.update({c: n for c, n in zip(listed.get("Code", []), listed.get("Company", [])) if c not in names})
    on_yahoo = lambda c: f"{c}.TW" in have or f"{c}.TWO" in have
    last = twse.groupby("code")["date"].max()
    cutoff = (pd.Timestamp(last.max()) - pd.Timedelta(days=30)).date().isoformat()
    ev_by_code = dict(tuple(events.groupby("code")))
    empty_ev = events.iloc[0:0]
    rows, prices = [], {}
    for code, g in twse.groupby("code"):
        if on_yahoo(code) or last[code] > cutoff:
            continue
        sym = f"TWN:{code}"
        p = twse_prices(g, ev_by_code.get(code, empty_ev), sym)
        if p.empty:
            continue
        prices[sym] = p
        rows.append({"symbol": sym, "iso3": "TWN", "exchange": "TAI", "exchange_name": "Taiwan",
                     "name": names.get(code, code), "currency": "TWD",
                     "exit_date": exit_of.get(code) or str(p["date"].iloc[-1]), "source": "TWSE",
                     "adjustment": ADJ_EXCHANGE if len(events) else ADJ_NONE, "adjusted": bool(len(events)),
                     "security_type": "Common"})
    for f in sorted((ex / "finmind").glob("*.parquet")):
        code = f.stem
        sym = f"TWN:{code}"
        if not re.fullmatch(r"[1-9]\d{3}", code):  # common stock only (6-digit codes are TDRs, ETFs, warrants)
            continue
        d = pd.read_parquet(f)
        if sym in prices or d.empty or on_yahoo(code):
            continue
        d = d[d["close"] > 0].sort_values("date")
        if d.empty:
            continue
        p = _frame(sym, pd.DataFrame({"date": d["date"].to_numpy(), "open": d["open"].to_numpy(),
                                      "high": d["max"].to_numpy(), "low": d["min"].to_numpy(),
                                      "close": d["close"].to_numpy(), "adj_close": d["close"].to_numpy(),
                                      "volume": d["Trading_Volume"].astype(float).to_numpy()}))
        prices[sym] = p
        exit_date = _roc(str(d["delisting_date"].dropna().iloc[0])) if d["delisting_date"].notna().any() else None
        rows.append({"symbol": sym, "iso3": "TWN", "exchange": "TWO?", "exchange_name": "Taiwan (TWSE or TPEx)",
                     "name": names.get(code, code), "currency": "TWD",
                     "exit_date": exit_date or exit_of.get(code) or str(p["date"].iloc[-1]),
                     "source": "FinMind", "adjustment": ADJ_NONE, "adjusted": False, "security_type": "Common"})
    return rows, prices


# ---------------------------------------------------------------- Brazil: B3 COTAHIST (raw)

B3_TYPE = {"3": "Common", "4": "Preferred", "5": "Preferred", "6": "Preferred", "7": "Preferred",
           "8": "Preferred", "11": "Unit"}


def b3_pick(gone: pd.DataFrame) -> pd.DataFrame:
    """One line per company (first four letters): the common line (…3) if it traded, else the longest-traded."""
    g = gone.assign(root=gone["codneg"].str[:4], common=gone["codneg"].str.endswith("3"))
    return (g.sort_values(["root", "common", "days"], ascending=[True, False, False])
            .groupby("root", as_index=False).head(1))


def bra(root: Path, have: set[str]) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    ex = equity_dir(root) / "exchange" / "BRA"
    b = pd.read_parquet(ex / "listing.parquet")
    eq = b[b["codneg"].str.fullmatch(r"[A-Z]{4}(3|4|5|6|7|8|11)") & (b["codbdi"] == "02")]
    on_yahoo = eq["codneg"].map(lambda s: f"{s}.SA" in have)
    live_isin = set(eq.loc[eq["traded_recently"] | on_yahoo, "isin"])
    live_roots = set(eq.loc[eq["traded_recently"] | on_yahoo, "codneg"].str[:4])
    gone = eq[~eq["traded_recently"] & ~on_yahoo & ~eq["isin"].isin(live_isin)
              & ~eq["codneg"].str[:4].isin(live_roots)]
    pick = b3_pick(gone)
    want = set(pick["codneg"])
    parts = []
    for f in sorted(ex.glob("cotahist_*.parquet")):
        if int(f.stem[-4:]) < REAL_START.year:
            continue
        d = pd.read_parquet(f, columns=["date", "codbdi", "codneg", "open", "high", "low", "close", "quantity"])
        parts.append(d[d["codneg"].isin(want) & (d["codbdi"] == "02")])
    allp = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    allp = allp[pd.to_datetime(allp["date"]) >= pd.Timestamp(REAL_START)]
    rows, prices = [], {}
    for r in pick.itertuples():
        g = allp[(allp["codneg"] == r.codneg) & (allp["close"] > 0)]
        if g.empty:
            continue
        sym = f"BRA:{r.codneg}"
        p = _frame(sym, g[["date", "open", "high", "low", "close"]].assign(
            adj_close=g["close"].to_numpy(), volume=g["quantity"].astype(float).to_numpy()))
        prices[sym] = p
        rows.append({"symbol": sym, "iso3": "BRA", "exchange": "SAO", "exchange_name": "São Paulo (B3)",
                     "name": r.name, "currency": "BRL", "exit_date": str(r.last_date), "source": "B3",
                     "adjustment": ADJ_NONE, "adjusted": False,
                     "security_type": B3_TYPE[re.sub(r"^[A-Z]{4}", "", r.codneg)]})
    return rows, prices


# ---------------------------------------------------------------- build and checks

COLUMNS = ["symbol", "iso3", "exchange", "exchange_name", "name", "currency", "exit_date", "source", "adjustment",
           "adjusted", "security_type", "listing_type", "sector", "industry", "size", "status"]


def build(root: Path, log=print) -> pd.DataFrame:
    root = Path(root)
    have = set(pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol"])["symbol"])
    rows, n_files = [], 0
    for name, fn in (("CHN", chn), ("TWN", twn), ("BRA", bra)):
        r, prices = fn(root, have)
        for sym, p in prices.items():
            path = price_path(root, name, sym)
            path.parent.mkdir(parents=True, exist_ok=True)
            p.to_parquet(path, index=False)
        for old in price_path(root, name, f"{name}:x").parent.glob(f"{name}:*.parquet"):
            if old.stem not in prices:  # no longer produced (a rule changed): remove, so no stale file is read
                old.unlink()
        rows += r
        n_files += len(prices)
        adj = sum(1 for x in r if x["adjusted"])
        log(f"{name}: {len(r)} delisted companies ({adj} adjusted, {len(r) - adj} raw)")
    df = pd.DataFrame(rows)
    df = df.assign(listing_type="primary", sector="Unclassified", industry="Unclassified", size="Unknown size",
                   status="Delisted")[COLUMNS]
    df.to_parquet(companies_path(root), index=False)
    return df


def _yahoo_returns(root: Path, iso3: str, symbol: str, as_symbol: str) -> pd.DataFrame:
    y = read_prices(root, iso3, symbol, ["date", "adj_close"]).sort_values("date")
    return pd.DataFrame({"symbol": as_symbol, "date": pd.to_datetime(y["date"]).to_numpy(),
                         "ret": y["adj_close"].pct_change().to_numpy()}).dropna()


def _returns(p: pd.DataFrame, as_symbol: str) -> pd.DataFrame:
    p = p.sort_values("date")
    return pd.DataFrame({"symbol": as_symbol, "date": pd.to_datetime(p["date"]).to_numpy(),
                         "ret": p["adj_close"].pct_change().to_numpy()}).dropna()


def check(root: Path, log=print) -> pd.DataFrame:
    """The adjustment methods on stocks that Yahoo also covers: share of daily returns within 0.5%, with and
    without the adjustment (so the adjustment's own effect is visible)."""
    from country_data.quality.verify import match_returns
    root = Path(root)
    have = set(pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol"])["symbol"])
    out = []
    # China: the live stocks BaoStock filled gaps for
    ex = equity_dir(root) / "exchange" / "CHN" / "daily"
    y, adj, raw, evs = [], [], [], []
    for f in sorted(ex.glob("*.parquet")):
        ys = _yahoo_chn(f.stem)
        if ys not in have or not price_path(root, "CHN", ys).exists():
            continue
        p = chn_prices(f, ys)
        if p.empty:
            continue
        d = pd.read_parquet(f)
        d = d[(d["tradestatus"].astype(str) == "1") & (d["close"] > 0)].sort_values("date")
        ev = d[(d["preclose"] - d["close"].shift()).abs() > 1e-6]
        evs.append(pd.DataFrame({"symbol": ys, "date": pd.to_datetime(ev["date"]).to_numpy()}))
        y.append(_yahoo_returns(root, "CHN", ys, ys))
        adj.append(_returns(p, ys))
        raw.append(_returns(p.assign(adj_close=p["close"]), ys))
    if y:
        Y, E = pd.concat(y), pd.concat(evs)
        for method, e in (("BaoStock close/preclose", adj), ("BaoStock raw close", raw)):
            e = pd.concat(e)
            out.append({"market": "CHN", "method": method, "stocks": len(adj), **match_returns(Y, e)})
            out.append({"market": "CHN", "method": method + " (event days)", "stocks": len(adj),
                        **match_returns(Y, e.merge(E, on=["symbol", "date"]))})
    # Taiwan: live TWSE codes Yahoo also has, TWSE day files + TWSE event prices
    twse, events = _twse_codes(root), twse_events(root)
    ev_by_code = dict(tuple(events.groupby("code")))
    y, adj, raw = [], [], []
    for code, g in twse.groupby("code"):
        if f"{code}.TW" not in have or not price_path(root, "TWN", f"{code}.TW").exists() or code not in ev_by_code:
            continue
        p = twse_prices(g, ev_by_code[code], f"{code}.TW")
        y.append(_yahoo_returns(root, "TWN", f"{code}.TW", f"{code}.TW"))
        adj.append(_returns(p, f"{code}.TW"))
        raw.append(_returns(p.assign(adj_close=p["close"]), f"{code}.TW"))
    if y:
        Y = pd.concat(y)
        ev_days = events.assign(date=pd.to_datetime(events["date"]), symbol=events["code"] + ".TW")[["symbol", "date"]]
        for method, e in (("TWSE close/event reference", adj), ("TWSE raw close", raw)):
            e = pd.concat(e)
            out.append({"market": "TWN", "method": method, "stocks": len(adj), **match_returns(Y, e)})
            out.append({"market": "TWN", "method": method + " (event days)", "stocks": len(adj),
                        **match_returns(Y, e.merge(ev_days, on=["symbol", "date"]))})
    df = pd.DataFrame(out)
    log(df.to_string(index=False))
    return df


def us_exits(root: Path) -> pd.DataFrame:
    """US companies that filed a delisting or deregistration (SEC Forms 25 and 15) after at least one annual
    report, one row per company with its first such filing. Dates only: SEC has no prices."""
    usa = equity_dir(root) / "exchange" / "USA"
    if not (usa / "sec_events.parquet").exists():
        return pd.DataFrame(columns=["cik", "name", "exit_date", "form"])
    ev = pd.read_parquet(usa / "sec_events.parquet")
    co = pd.read_parquet(usa / "sec_companies.parquet", columns=["cik", "name", "annual_reports"])
    ev = ev[ev["form"].isin(["25", "25-NSE", "15-12B"])].sort_values("filed")
    first = ev.groupby("cik", as_index=False).first()[["cik", "filed", "form"]]
    m = first.merge(co, on="cik")
    return m[m["annual_reports"] > 0].rename(columns={"filed": "exit_date"})[["cik", "name", "exit_date", "form"]]
