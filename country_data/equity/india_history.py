"""India before 2010: NSE cash-market daily files (bhavcopies) from NSE's first equity session in November 1994,
for the years the Scraper lake does not hold (its NSE files start 2010-01-01).

  python -m country_data india-history download     raw daily files -> data/raw/nse_bhav/<year>/ (resumable)
  python -m country_data india-history build        all files -> curated/equity/exchange/IND/nse_1994_2010.parquet
  python -m country_data india-history splice       under the lake's 2010+ prices; pre-2010 exits added as delisted
  python -m country_data india-history status

One client, one host, a pause between requests. 404 = no session that day (holiday), remembered in missing.json.
HTTP 401/403/429 or a bot-check page stops the run: it is never worked around.

Adjustment: on an ex-date NSE sets the previous close to the adjusted base price, so factor = PREVCLOSE / prior
CLOSE (1 on ordinary days) captures splits, bonuses and rights; ordinary dividends are not adjusted before 2010.
NSE did not always do so (Reliance's 1:1 bonuses of 1997 and 2009 kept the unadjusted previous close), so the splice
also applies the splits and bonuses the Scraper lake records before 2010 but leaves unapplied (flag
outside_trading), each only where the price moved by that factor within days of the recorded ex-date.
Checked on Dec 2009 - Feb 2010 against the lake: daily returns match on 99.8% of overlap days once 8 Feb 2010 is
left out (the lake lacks the Saturday 6 Feb 2010 session; known issue ind-weekend-sessions).
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

URL = "https://nsearchives.nseindia.com/content/historical/EQUITIES/{d:%Y}/{mon}/cm{d:%d}{mon}{d:%Y}bhav.csv.zip"
FIRST = date(1994, 11, 3)   # NSE capital-market segment opened in November 1994
LAST = date(2010, 6, 30)    # six months of overlap with the lake (2010+) for the check
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
UA = {"User-Agent": "Mozilla/5.0 (country-data research pipeline)"}
PAUSE = 0.7


class Blocked(Exception):
    pass


def raw_dir(root: Path) -> Path:
    return root / "raw" / "nse_bhav"


def path_for(root: Path, d: date) -> Path:
    return raw_dir(root) / f"{d:%Y}" / f"cm{d:%d}{MON[d.month - 1]}{d:%Y}bhav.csv.zip"


def days(first: date = FIRST, last: date = LAST):
    """Every calendar day: NSE has held weekend sessions (e.g. Saturday 6 Feb 2010); without them the next
    day's previous close would look like a corporate action. Non-session days answer 404 once and are remembered."""
    d = first
    while d <= last:
        yield d
        d += timedelta(days=1)


def _missing(root: Path) -> set[str]:
    p = raw_dir(root) / "missing.json"
    return set(json.loads(p.read_text())) if p.exists() else set()


def download(root: Path, first: date = FIRST, last: date = LAST, log=print) -> dict:
    missing, s = _missing(root), requests.Session()
    s.headers.update(UA)
    got = gone = errors = 0
    todo = [d for d in days(first, last) if not path_for(root, d).exists() and d.isoformat() not in missing]
    log(f"NSE daily files {first}..{last}: {len(todo)} to fetch")
    for i, d in enumerate(todo, 1):
        url = URL.format(d=d, mon=MON[d.month - 1])
        for attempt in range(1, 6):
            try:
                r = s.get(url, timeout=(20, 120))
            except requests.RequestException as e:
                if attempt == 5:
                    errors += 1
                    log(f"  {d}: {type(e).__name__}, skipped for now")
                time.sleep(5 * attempt)
                continue
            if r.status_code in (401, 403, 429) or (b"<html" in r.content[:200].lower() and r.status_code == 200):
                raise Blocked(f"NSE answered HTTP {r.status_code} on {d}; stopped (not worked around)")
            if r.status_code == 404:
                missing.add(d.isoformat())
                gone += 1
            elif r.status_code >= 500:
                time.sleep(5 * attempt)
                continue
            elif r.ok and r.content[:2] == b"PK":
                p = path_for(root, d)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(r.content)
                got += 1
            break
        if i % 100 == 0 or i == len(todo):
            (raw_dir(root) / "missing.json").write_text(json.dumps(sorted(missing)))
            log(f"  {i}/{len(todo)}: {got} files, {gone} non-session days, {errors} errors (last {d})")
        time.sleep(PAUSE)
    (raw_dir(root) / "missing.json").write_text(json.dumps(sorted(missing)))
    return {"files": got, "non_session": gone, "errors": errors}


def status(root: Path) -> dict:
    files = sorted(raw_dir(root).glob("*/cm*bhav.csv.zip"))
    all_days = list(days())
    missing = _missing(root)
    return {"files": len(files), "non_session_days": len(missing),
            "left": len(all_days) - len(files) - len(missing),
            "first": files[0].name if files else None, "last": files[-1].name if files else None}


# ---------------------------------------------------------------- build: adjusted prices 1994-2010

SERIES = ("EQ", "BE", "BZ")  # rolling settlement, trade-for-trade, and Z-group trade-for-trade: one company's equity
ADJ_TOL = 0.002              # |PREVCLOSE / prior CLOSE - 1| below this is rounding, not a corporate action
HISTORY = "nse_1994_2010.parquet"
ADJUSTMENT = ("NSE previous-close reference before 2010 (splits, bonuses, rights; ordinary dividends not adjusted), "
              "plus the lake's pre-2010 splits and bonuses where the price confirms them, "
              "scaled to the lake's adjusted close on the first common day; lake corporate-action factors from 2010")


def _read_day(p: Path) -> pd.DataFrame:
    import io
    import zipfile
    with zipfile.ZipFile(p) as z:
        df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), dtype=str)
    df.columns = [c.strip().upper() for c in df.columns]
    df = df[df["SERIES"].str.strip().isin(SERIES)]
    out = pd.DataFrame({"symbol": df["SYMBOL"].str.strip(), "series": df["SERIES"].str.strip(),
                        "date": pd.to_datetime(df["TIMESTAMP"].str.strip(), format="%d-%b-%Y")})
    for src, dst in (("OPEN", "open"), ("HIGH", "high"), ("LOW", "low"), ("CLOSE", "close"),
                     ("PREVCLOSE", "prevclose"), ("TOTTRDQTY", "volume"), ("TOTTRDVAL", "value")):
        out[dst] = pd.to_numeric(df[src], errors="coerce")
    return out


def _rename(df: pd.DataFrame, changes: pd.DataFrame) -> pd.DataFrame:
    """Rows of an old symbol dated before its change take the new symbol; applied in date order, so chains
    (A -> B -> C) resolve and a symbol later reused by another company keeps its later rows."""
    import numpy as np
    df = df.reset_index(drop=True)
    sym = df["symbol"].to_numpy(dtype=object, copy=True)
    dates = df["date"].to_numpy()
    pos = {k: np.asarray(v) for k, v in df.groupby("symbol").indices.items()}
    for old, new, eff in changes[["old", "new", "eff"]].itertuples(index=False):
        idx = pos.get(old)
        if idx is None or not len(idx):
            continue
        before = dates[idx] < np.datetime64(eff)
        if not before.any():
            continue
        sym[idx[before]] = new
        pos[new] = np.concatenate([pos.get(new, np.array([], dtype=int)), idx[before]])
        pos[old] = idx[~before]
    return df.assign(symbol=sym)


def build(root: Path, log=print) -> dict:
    """All daily files -> one table of split/bonus-adjusted prices per symbol (latest NSE symbol as of mid-2010)."""
    files = sorted(raw_dir(root).glob("*/cm*bhav.csv.zip"))
    if not files:
        raise FileNotFoundError("no NSE daily files; run `india-history download` first")
    df = pd.concat([_read_day(p) for p in files], ignore_index=True)
    # one row per symbol and day: the rolling-settlement series first
    df["rank"] = df["series"].map({s: i for i, s in enumerate(SERIES)})
    df = df.sort_values(["symbol", "date", "rank"]).drop_duplicates(["symbol", "date"]).drop(columns="rank")
    sc = pd.read_csv(raw_dir(root) / "symbolchange.csv", dtype=str)
    sc.columns = [c.strip() for c in sc.columns]
    changes = pd.DataFrame({"old": sc["OLD SYMBOL"].str.strip(), "new": sc["NEW SYMBOL"].str.strip(),
                            "eff": pd.to_datetime(sc["EFFECTIVE DATE"].str.strip(), format="%d-%b-%Y")})
    changes = changes.sort_values("eff")  # every change to today: the lake names companies by their latest symbol
    df = _rename(df, changes)
    df = df.sort_values(["symbol", "date"]).drop_duplicates(["symbol", "date"], keep="last").reset_index(drop=True)
    prior = df.groupby("symbol")["close"].shift()
    f = (df["prevclose"] / prior).where(prior.notna() & df["prevclose"].gt(0), 1.0)
    df["factor"] = f.where((f - 1).abs() >= ADJ_TOL, 1.0)
    # a day on which many stocks' previous close differs from the stored prior close follows a session we do not
    # hold; corporate actions never touch a fifth of the market on one day
    share = df.groupby("date")["factor"].transform(lambda x: (x != 1).mean())
    gaps = sorted(df.loc[share > 0.2, "date"].dt.date.astype(str).unique())
    df.loc[share > 0.2, "factor"] = 1.0
    if gaps:
        log(f"  days after a missing session (factors reset): {gaps}")
    out = raw_dir(root).parents[1] / "curated" / "equity" / "exchange" / "IND"
    out.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / HISTORY, index=False)
    n_ca = int((df["factor"] != 1).sum())
    log(f"NSE 1994-2010: {len(df):,} rows, {df['symbol'].nunique():,} symbols, {df['date'].nunique():,} days, "
        f"{n_ca:,} corporate-action days, {len(changes):,} symbol changes applied")
    return {"rows": len(df), "symbols": int(df["symbol"].nunique()), "days": int(df["date"].nunique()),
            "corporate_action_days": n_ca}


# ---------------------------------------------------------------- lake splits and bonuses before 2010

LAKE_START = pd.Timestamp("2010-01-04")  # the lake's first NSE session; its factors before it are not applied
CONFIRM_DAYS = (-5, 21)  # calendar days around the recorded ex-date in which the price must move by the factor
CONFIRM_TOL = 0.15       # |price ratio / factor - 1| that counts as that move


def lake_events(snapshot: Path) -> pd.DataFrame:
    """Splits and bonuses before 2010 that the lake records but does not apply: symbol (the security's latest NSE
    symbol, as the history uses), ex_date, factor (new shares' price / old, e.g. 0.5 for a 1:1 bonus)."""
    f = pd.read_parquet(snapshot / "derived" / "factors.parquet")
    f["ex_date"] = pd.to_datetime(f["ex_date"])
    f = f[~f["apply"].astype(bool) & (f["flag"] == "outside_trading") & f["kind"].isin(["split", "bonus"])
          & (f["ex_date"] < LAKE_START)]
    px = pd.read_parquet(snapshot / "derived" / "prices.parquet", columns=["symbol", "security_id", "date"])
    last = px.sort_values("date").groupby("security_id")["symbol"].last()
    return pd.DataFrame({"symbol": f["security_id"].map(last), "ex_date": f["ex_date"],
                         "factor": f["factor"].astype(float)}).dropna().reset_index(drop=True)


def confirm_events(h: pd.DataFrame, events: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """One symbol's history (date, close, factor) with each recorded split or bonus set as the factor of the day
    the close moved by it (closest match within CONFIRM_DAYS of the ex-date). An event already caught from NSE's
    previous close, or with no matching move, changes nothing. Returns the history and the number applied."""
    h = h.sort_values("date").reset_index(drop=True)
    ratio = h["close"] / h["close"].shift()
    applied = 0
    for ex, fac in zip(events["ex_date"], events["factor"]):
        w = h["date"].between(ex + pd.Timedelta(days=CONFIRM_DAYS[0]), ex + pd.Timedelta(days=CONFIRM_DAYS[1]))
        if not w.any() or ((h.loc[w, "factor"] != 1) & ((h.loc[w, "factor"] / fac - 1).abs() < CONFIRM_TOL)).any():
            continue
        err = (ratio[w] / fac - 1).abs().dropna()
        if len(err) and err.min() < CONFIRM_TOL:
            h.loc[err.idxmin(), "factor"] = fac
            applied += 1
    return h, applied


def _record_actions(root: Path, name: str, days: pd.Series, factors: pd.Series) -> None:
    """Add the pre-2010 adjustments the splice applied (factor != 1 on a day) to the company's corporate-action file
    as split rows (split = 1 / factor), so every step in adj_close / close has a recorded action behind it."""
    from country_data.equity.prices import action_path
    keep = factors.to_numpy() != 1
    if not keep.any():
        return
    new = pd.DataFrame({"symbol": name, "date": pd.to_datetime(days[keep]).dt.strftime("%Y-%m-%d").to_numpy(),
                        "dividend": 0.0, "split": 1 / factors[keep].to_numpy(dtype=float)})
    p = action_path(root, "IND", name)
    old = pd.read_parquet(p) if p.exists() else None
    if old is not None:
        old = old[pd.to_datetime(old["date"]) >= pd.Timestamp("2010-01-01")]  # idempotent: pre-2010 rows are rewritten
        new = pd.concat([new, old], ignore_index=True)
    p.parent.mkdir(parents=True, exist_ok=True)
    new.sort_values("date").reset_index(drop=True).to_parquet(p, index=False)


def splice(root: Path, log=print) -> dict:
    """Put the 1994-2010 history under each company's lake prices (anchored on the first common day, checked on
    the overlap), and add companies that left NSE before 2010 as delisted (IND:<symbol>). Idempotent; runs after
    `india` (india_lake), which rewrites the lake files and the company table."""
    import numpy as np
    from country_data.equity.prices import price_path
    root = Path(root)
    ex = root / "curated" / "equity" / "exchange" / "IND"
    hist = pd.read_parquet(ex / HISTORY)
    comp_path = root / "curated" / "equity" / "india_companies.parquet"
    comp = pd.read_parquet(comp_path)
    start = pd.Timestamp("2010-01-01")
    stats = {"extended": 0, "new_delisted": 0, "anchor_mismatch": 0, "overlap_days": 0, "overlap_match": 0,
             "lake_events": 0, "lake_events_applied": 0}
    try:
        from country_data.equity.india_lake import latest_snapshot
        events = lake_events(latest_snapshot())
    except (FileNotFoundError, OSError):
        events = pd.DataFrame(columns=["symbol", "ex_date", "factor"])
    stats["lake_events"] = len(events)
    ev_by = dict(tuple(events.groupby("symbol")))
    added = []
    for sym, h in hist.groupby("symbol", sort=False):
        h = h.sort_values("date").reset_index(drop=True)
        if sym in ev_by:
            h, k = confirm_events(h, ev_by[sym])
            stats["lake_events_applied"] += k
        cands = [f"{sym}.NS", f"IND:{sym}"]
        lake, path = None, None
        for c in cands:
            p = price_path(root, "IND", c)
            if p.exists():
                lk = pd.read_parquet(p)
                lk = lk[pd.to_datetime(lk["date"]) >= start]
                if len(lk) and pd.to_datetime(lk["date"]).min() <= h["date"].max():
                    lake, path, name = lk, p, c
                    break
        if lake is not None:
            lake = lake.assign(date=pd.to_datetime(lake["date"])).sort_values("date")
            L = lake["date"].iloc[0]
            hh = h[h["date"] <= L]
            if hh.empty or hh["date"].iloc[-1] != L:
                stats["anchor_mismatch"] += 1
                continue
            lc, hc = float(lake["close"].iloc[0]), float(hh["close"].iloc[-1])
            if not (hc > 0 and abs(lc / hc - 1) < 0.01):
                stats["anchor_mismatch"] += 1
                continue
            # adjusted on the overlap, anchored at L, against the lake's adjusted returns
            ov = h[h["date"] >= L].set_index("date")
            ov_adj = ov["close"] * ov["factor"].iloc[::-1].cumprod().iloc[::-1].shift(-1, fill_value=1.0)
            r1 = ov_adj.pct_change().dropna()
            r2 = lake.set_index("date")["adj_close"].pct_change().reindex(r1.index).dropna()
            r1 = r1.reindex(r2.index)
            stats["overlap_days"] += len(r2)
            stats["overlap_match"] += int(((r1 - r2).abs() < 0.005).sum())
            scale = float(lake["adj_close"].iloc[0]) / hc
            cum = hh["factor"].iloc[::-1].cumprod().iloc[::-1].shift(-1, fill_value=1.0)  # factors after each day, up to L
            pre = hh[hh["date"] < L]
            adj = (pre["close"] * cum.iloc[:len(pre)].to_numpy() * scale).to_numpy()
            day = pre["date"].dt.strftime("%Y-%m-%d")  # the lake stores dates as text
            new = pd.DataFrame({"symbol": name, "date": day, "open": pre["open"], "high": pre["high"],
                                "low": pre["low"], "close": pre["close"], "adj_close": adj,
                                "volume": pre["volume"].astype(float), "available_from": day})
            _record_actions(root, name, hh["date"], hh["factor"])
            full = pd.read_parquet(path)
            full = full[pd.to_datetime(full["date"]) >= start]
            pd.concat([new.astype(full.dtypes.to_dict()), full], ignore_index=True).to_parquet(path, index=False)
            stats["extended"] += 1
        elif h["date"].max() < start:
            name = f"IND:{sym}"
            p = price_path(root, "IND", name)
            if p.exists():  # a different, later company under the same delisted name
                name = f"IND:{sym}~{h['date'].max():%Y}"
                p = price_path(root, "IND", name)
            cum = h["factor"].iloc[::-1].cumprod().iloc[::-1].shift(-1, fill_value=1.0)
            day = h["date"].dt.strftime("%Y-%m-%d")
            pd.DataFrame({"symbol": name, "date": day, "open": h["open"], "high": h["high"], "low": h["low"],
                          "close": h["close"], "adj_close": h["close"] * cum, "volume": h["volume"].astype(float),
                          "available_from": day}).to_parquet(p, index=False)
            _record_actions(root, name, h["date"], h["factor"])
            added.append({"symbol": name, "iso3": "IND", "exchange": "NSI", "exchange_name": "NSE (daily files 1994-2010)",
                          "name": sym, "currency": "INR", "exit_date": f"{h['date'].max():%Y-%m-%d}",
                          "source": "NSE bhavcopy 1994-2010",
                          "adjustment": "NSE previous-close reference (splits, bonuses, rights; ordinary dividends not adjusted)",
                          "adjusted": True, "security_type": "Common", "listing_type": "primary", "status": "Delisted"})
            stats["new_delisted"] += 1
    if added:
        comp = comp[~comp["symbol"].isin({a["symbol"] for a in added})]
        add = pd.DataFrame(added)
        pd.concat([comp, add], ignore_index=True).to_parquet(comp_path, index=False)
    stats["overlap_match_share"] = round(stats["overlap_match"] / max(stats["overlap_days"], 1), 4)
    log(f"India 1994-2010 splice: {stats}")
    return stats
