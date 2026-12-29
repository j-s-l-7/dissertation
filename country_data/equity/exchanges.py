"""Exchange-sourced company prices: each country's own official files, independent of Yahoo.

Each source runs against its own host, so it can run beside the Yahoo download without adding to Yahoo's
throttling. Files land in data/curated/equity/exchange/<ISO3>/ and never overwrite the Yahoo files.

Prices here are RAW (as traded: no split or dividend adjustment) and, for Brazil before July 1994, in old
currencies. They feed delisted-company coverage, longer history and verification; they are kept out of the
Screen and Markets returns until adjusted.

  python -m country_data exchange b3 [--years 1986 2026]     Brazil, B3 COTAHIST annual files (from 1986)
"""
from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from country_data.equity.prices import equity_dir

UA = {"User-Agent": "Mozilla/5.0 (country-data research pipeline)"}


def download_resume(url: str, path: Path, headers: dict, attempts: int = 8, log=print) -> Path:
    """Download to `path`, resuming from the partial file after a dropped connection (HTTP Range)."""
    import time
    part = path.with_suffix(path.suffix + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        h = dict(headers, **({"Range": f"bytes={have}-"} if have else {}))
        try:
            with requests.get(url, headers=h, stream=True, timeout=(30, 300)) as r:
                if r.status_code == 416:  # nothing left to fetch
                    break
                r.raise_for_status()
                mode = "ab" if have and r.status_code == 206 else "wb"  # 200 = server ignored Range: start over
                with open(part, mode) as fh:
                    for chunk in r.iter_content(chunk_size=1 << 22):
                        fh.write(chunk)
            break
        except (requests.RequestException, OSError) as e:
            log(f"download {path.name}: attempt {attempt} stopped at {part.stat().st_size / 1e6:.0f} MB ({str(e)[:60]}); resuming")
            time.sleep(min(60, 5 * attempt))
    else:
        raise RuntimeError(f"{path.name}: gave up after {attempts} attempts")
    part.replace(path)
    return path


def on_hotspot() -> bool:
    """True on a phone's hotspot: macOS marks an iPhone's as an expensive network, and an Android phone says so when it hands
    out the address. The largest downloads stop there and go on at their next run, so they never use up a phone's data."""
    import re
    import subprocess
    ask = lambda *cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
    try:
        interface = re.search(r"interface: (\S+)", ask("route", "-n", "get", "default"))
        return bool(interface) and ("IsExpensive : TRUE" in ask("ipconfig", "getsummary", interface[1])
                                    or "ANDROID_METERED" in ask("ipconfig", "getpacket", interface[1]))
    except (OSError, subprocess.SubprocessError):  # not a Mac
        return False


def exchange_dir(root: Path, iso3: str) -> Path:
    return equity_dir(root) / "exchange" / iso3


# ---------------------------------------------------------------- Brazil: B3 COTAHIST

B3_URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{year}.ZIP"
# Field positions (1-based, inclusive) from B3's "SeriesHistoricas_Layout.pdf", read 2026-12-02.
B3_FIELDS = {
    "date": (3, 10), "codbdi": (11, 12), "codneg": (13, 24), "tpmerc": (25, 27), "nomres": (28, 39),
    "especi": (40, 49), "open": (57, 69), "high": (70, 82), "low": (83, 95), "avg": (96, 108), "close": (109, 121),
    "trades": (148, 152), "quantity": (153, 170), "value": (171, 188), "fatcot": (211, 217), "isin": (231, 242),
    "dismes": (243, 245),
}
B3_CASH = "010"  # TPMERC 010 = VISTA (cash market); 017 auction, 020 odd lot, 030 forward, 070/080 options
# Brazilian currency eras (labels only; values are stored as quoted, not converted)
B3_ERAS = [("1986-02-28", "CZ$ cruzado"), ("1989-01-16", "NCz$ cruzado novo"), ("1990-03-16", "Cr$ cruzeiro"),
           ("1993-08-01", "CR$ cruzeiro real"), ("1994-07-01", "R$ real")]


def b3_parse(lines) -> pd.DataFrame:
    """Cash-market rows of a COTAHIST file. Prices: 2 implied decimals, quoted per FATCOT shares (1 or 1000)."""
    rows = []
    for raw in lines:
        line = raw.decode("latin-1") if isinstance(raw, bytes) else raw
        if not line.startswith("01") or line[24:27] != B3_CASH:
            continue
        rows.append({k: line[a - 1:b].strip() for k, (a, b) in B3_FIELDS.items()})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d").dt.date
    fat = pd.to_numeric(df["fatcot"], errors="coerce").replace(0, 1).fillna(1)
    for c in ("open", "high", "low", "avg", "close"):
        df[c] = pd.to_numeric(df[c], errors="coerce") / 100 / fat
    df["value"] = pd.to_numeric(df["value"], errors="coerce") / 100
    for c in ("trades", "quantity", "dismes"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    df["fatcot"] = fat.astype(int)
    era = pd.Series("CZ$ cruzado (or older)", index=df.index)
    for start, label in B3_ERAS:
        era[pd.to_datetime(df["date"]) >= pd.Timestamp(start)] = label
    df["currency_era"] = era
    df["isin"] = df["isin"].where(df["isin"].str.len() == 12)
    return df.drop(columns=["tpmerc"])


def b3_year(root: Path, year: int, log=print) -> int:
    out = exchange_dir(root, "BRA") / f"cotahist_{year}.parquet"
    if out.exists() and year < date.today().year:
        return -1  # past years never change: keep
    raw = Path(root) / "raw" / "b3" / f"COTAHIST_A{year}.ZIP"
    if not raw.exists() or year >= date.today().year:
        download_resume(B3_URL.format(year=year), raw, UA, log=log)
    with zipfile.ZipFile(raw) as z:
        with z.open(z.namelist()[0]) as fh:
            df = b3_parse(fh)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out.with_suffix(".tmp"), index=False)
    out.with_suffix(".tmp").replace(out)
    log(f"B3 {year}: {len(df):,} cash-market rows, {df['codneg'].nunique():,} tickers, {df['isin'].nunique():,} ISINs")
    return len(df)


def b3_listing(root: Path) -> pd.DataFrame:
    """One row per ticker: name, ISIN, first and last trading day, and whether it still traded at the end."""
    files = sorted(exchange_dir(root, "BRA").glob("cotahist_*.parquet"))
    df = pd.concat((pd.read_parquet(f, columns=["date", "codneg", "isin", "nomres", "especi", "codbdi"]) for f in files),
                   ignore_index=True)
    last_day = df["date"].max()
    g = df.sort_values("date").groupby("codneg")
    out = g.agg(name=("nomres", "last"), isin=("isin", "last"), especi=("especi", "last"), codbdi=("codbdi", "last"),
                first_date=("date", "min"), last_date=("date", "max"), days=("date", "size")).reset_index()
    out["traded_recently"] = pd.to_datetime(out["last_date"]) >= pd.Timestamp(last_day) - pd.Timedelta(days=30)
    out.to_parquet(exchange_dir(root, "BRA") / "listing.parquet", index=False)
    return out


def b3_run(root: Path, first: int = 1986, last: int | None = None, log=print) -> pd.DataFrame:
    last = last or date.today().year
    for y in range(first, last + 1):
        try:
            b3_year(root, y, log)
        except Exception as e:  # noqa: BLE001 - one bad year should not stop the rest
            log(f"B3 {y} FAILED: {str(e)[:120]}")
    return b3_listing(root)


# ---------------------------------------------------------------- Taiwan: TWSE all-stock daily files

TWSE_DAY = "https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={d}&type=ALLBUT0999"
TWSE_DELISTED = "https://openapi.twse.com.tw/v1/company/suspendListingCsvAndHtml"
TWSE_FIRST = date(2004, 2, 11)  # MI_INDEX rejects earlier dates (probed 2026-12-02)
TW_COLS = {"證券代號": "code", "證券名稱": "name", "成交股數": "volume", "成交筆數": "trades", "成交金額": "value",
           "開盤價": "open", "最高價": "high", "最低價": "low", "收盤價": "close"}


class Blocked(Exception):
    pass


def twse_parse(j: dict) -> pd.DataFrame:
    """The all-stock table of one MI_INDEX reply (found by its column names), numbers cleaned; '--' = no trade."""
    for t in j.get("tables") or []:
        fields = t.get("fields") or []
        if "證券代號" in fields and "收盤價" in fields:
            df = pd.DataFrame(t.get("data") or [], columns=fields)[[c for c in TW_COLS if c in fields]].rename(columns=TW_COLS)
            for c in ("volume", "trades", "value", "open", "high", "low", "close"):
                if c in df:
                    df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", ""), errors="coerce")
            df["code"] = df["code"].astype(str).str.strip()
            return df
    return pd.DataFrame(columns=list(TW_COLS.values()))


def twse_day_path(root: Path, d: date) -> Path:
    return exchange_dir(root, "TWN") / "daily" / f"{d:%Y%m%d}.parquet"


def twse_day(root: Path, d: date, session=None) -> pd.DataFrame:
    """One trading day (cached). A holiday is stored as an empty file, so it is not asked again."""
    path = twse_day_path(root, d)
    if path.exists():
        return pd.read_parquet(path)
    r = (session or requests).get(TWSE_DAY.format(d=f"{d:%Y%m%d}"), headers=UA, timeout=90)
    try:
        j = r.json()
    except ValueError as e:  # TWSE answers an HTML page when it blocks a client
        raise Blocked(f"non-JSON reply ({r.status_code})") from e
    df = twse_parse(j) if j.get("stat") == "OK" else pd.DataFrame(columns=list(TW_COLS.values()))
    df.insert(0, "date", d)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path.with_suffix(".tmp"), index=False)
    path.with_suffix(".tmp").replace(path)
    return df


TWSE_EVENTS = {
    # ex-rights / ex-dividend: close before the ex-date and the exchange's reference price for that day (2003+)
    "TWT49U": {"first": 2003, "date": "資料日期", "code": "股票代號", "name": "股票名稱", "before": "除權息前收盤價",
               "ref": "除權息參考價", "kind": "dividend or rights"},
    # capital reductions: last close before the halt and the reference price on resumption (2011+)
    "TWTAUU": {"first": 2011, "date": "恢復買賣日期", "code": "股票代號", "name": "名稱", "before": "停止買賣前收盤價格",
               "ref": "恢復買賣參考價", "kind": "capital reduction"},
}


def _roc_date(s: str) -> str | None:
    """'99年01月14日' or '099/01/14' (Republic of China calendar) -> '2010-01-14'."""
    import re
    m = re.fullmatch(r"\s*(\d{2,3})\D(\d{1,2})\D(\d{1,2})\D?\s*", str(s))
    return f"{int(m[1]) + 1911}-{int(m[2]):02d}-{int(m[3]):02d}" if m else None


def twse_events(root: Path, pause: float = 3.0, log=print) -> pd.DataFrame:
    """TWSE corporate-action reference prices, one request per table and year, saved to exchange/TWN/events.parquet.
    On an event date the day's return is close / reference price, not close / previous close."""
    import time
    rows = []
    for table, spec in TWSE_EVENTS.items():
        for year in range(spec["first"], date.today().year + 1):
            r = requests.get(f"https://www.twse.com.tw/exchangeReport/{table}", headers=UA, timeout=90,
                             params={"response": "json", "startDate": f"{year}0101", "endDate": f"{year}1231"})
            j = r.json()
            fields, data = j.get("fields") or [], j.get("data") or []
            if j.get("stat") != "OK" or not fields:
                log(f"TWSE {table} {year}: {j.get('stat')}")
            for row in data:
                x = dict(zip(fields, row))
                rows.append({"table": table, "kind": spec["kind"], "date": _roc_date(x.get(spec["date"], "")),
                             "code": str(x.get(spec["code"], "")).strip(), "name": x.get(spec["name"]),
                             "close_before": pd.to_numeric(str(x.get(spec["before"], "")).replace(",", ""), errors="coerce"),
                             "ref_price": pd.to_numeric(str(x.get(spec["ref"], "")).replace(",", ""), errors="coerce")})
            log(f"TWSE {table} {year}: {len(data)} events")
            time.sleep(pause)
    df = pd.DataFrame(rows).dropna(subset=["date", "ref_price"])
    out = exchange_dir(root, "TWN") / "events.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    return df


def twse_delisted(root: Path) -> pd.DataFrame:
    r = requests.get(TWSE_DELISTED, headers=UA, timeout=90)
    df = pd.DataFrame(r.json())
    out = exchange_dir(root, "TWN") / "delisted.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    return df


def twse_todo(root: Path, start: date = TWSE_FIRST, end: date | None = None) -> list[date]:
    return [d.date() for d in pd.bdate_range(start, end or date.today()) if not twse_day_path(root, d.date()).exists()]


def _twse_worker(args) -> int:
    root, days, pause = args
    return twse_run(Path(root), days=days, pause=pause, fetch_delisted=False,
                    log=lambda m: print(f"[{days[0]}..{days[-1]}] {m}", flush=True))


def twse_parallel(root: Path, workers: int = 3, pause: float = 4.0, log=print) -> int:
    """Split the remaining days into `workers` contiguous ranges, one process each. TWSE's replies take about
    11 s, so 3 clients make roughly one request every 5 s, well under the rate that triggers its block; each
    client still backs off on its own if it sees a block page."""
    from concurrent.futures import ProcessPoolExecutor
    todo = twse_todo(root)
    try:
        twse_delisted(root)
    except Exception as e:  # noqa: BLE001
        log(f"TWSE delisted list FAILED: {str(e)[:100]}")
    if not todo:
        return 0
    k = max(1, min(workers, len(todo)))
    size = -(-len(todo) // k)
    chunks = [todo[i:i + size] for i in range(0, len(todo), size)]
    log(f"TWSE: {len(todo)} days left in {len(chunks)} parallel ranges")
    with ProcessPoolExecutor(max_workers=len(chunks)) as ex:
        return sum(ex.map(_twse_worker, [(str(root), c, pause) for c in chunks]))


def twse_run(root: Path, start: date = TWSE_FIRST, end: date | None = None, pause: float = 4.0,
             max_backoffs: int = 4, log=print, days: list[date] | None = None, fetch_delisted: bool = True) -> int:
    """Every weekday from `start` to `end` (or the given `days`), one paced request each, oldest first; cached
    days are skipped."""
    import time
    todo = [d for d in (days if days is not None else twse_todo(root, start, end)) if not twse_day_path(root, d).exists()]
    days = todo
    log(f"TWSE: {len(days)} weekdays, {len(todo)} to fetch (about {len(todo) * (pause + 7) / 3600:.1f} h)")
    s, done, backoff = requests.Session(), 0, 0
    if fetch_delisted:
        try:
            twse_delisted(root)
        except Exception as e:  # noqa: BLE001
            log(f"TWSE delisted list FAILED: {str(e)[:100]}")
    for d in todo:
        while True:
            try:
                df = twse_day(root, d, s)
                backoff = 0
                break
            except (Blocked, requests.RequestException) as e:
                backoff += 1
                if backoff > max_backoffs:
                    log(f"TWSE stopped at {d}: {e}")
                    return done
                wait = 300 * 2 ** (backoff - 1)
                log(f"TWSE {d}: {e}; waiting {wait}s")
                time.sleep(wait)
        done += 1
        if done % 50 == 0:
            log(f"TWSE {d}: {done}/{len(todo)} days, {len(df)} stocks that day")
        time.sleep(pause)
    return done


# ---------------------------------------------------------------- China: BaoStock (A-shares from 1990, delisted included)

BS_FIELDS = "date,open,high,low,close,preclose,volume,amount,turn,tradestatus,pctChg,isST"


def bs_rows(rs) -> list[list[str]]:
    out = []
    while rs.error_code == "0" and rs.next():
        out.append(rs.get_row_data())
    if rs.error_code != "0":
        raise ConnectionError(f"baostock {rs.error_code}: {rs.error_msg}")
    return out


def baostock_listing(root: Path) -> pd.DataFrame:
    """Every A-share BaoStock knows (type 1 = stock), with listing date, exit date and status (0 = delisted)."""
    import baostock as bs
    bs.login()
    try:
        rs = bs.query_stock_basic()
        df = pd.DataFrame(bs_rows(rs), columns=rs.fields)
    finally:
        bs.logout()
    df = df[df["type"] == "1"].rename(columns={"code_name": "name", "ipoDate": "ipo_date", "outDate": "out_date"})
    df["delisted"] = df["status"] == "0"
    out = exchange_dir(root, "CHN") / "listing.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    return df


def _bs_worker(args) -> tuple[int, int]:
    """One BaoStock session: raw daily prices and adjustment factors for its share of codes (resumable)."""
    root, codes, worker = args
    import time
    import baostock as bs
    ddir, adir = exchange_dir(root, "CHN") / "daily", exchange_dir(root, "CHN") / "adjust"
    ddir.mkdir(parents=True, exist_ok=True)
    adir.mkdir(parents=True, exist_ok=True)
    log = exchange_dir(root, "CHN") / f"worker{worker}.log"
    done = failed = 0
    bs.login()
    for code, start, end in codes:
        path = ddir / f"{code}.parquet"
        if path.exists():
            continue
        for attempt in range(3):
            try:
                rs = bs.query_history_k_data_plus(code, BS_FIELDS, start_date=start or "1990-01-01",
                                                  end_date=end or date.today().isoformat(), frequency="d", adjustflag="3")
                df = pd.DataFrame(bs_rows(rs), columns=BS_FIELDS.split(","))
                ra = bs.query_adjust_factor(code=code, start_date="1990-01-01", end_date=date.today().isoformat())
                adj = pd.DataFrame(bs_rows(ra), columns=ra.fields)
                for c in ("open", "high", "low", "close", "preclose", "volume", "amount", "turn", "pctChg"):
                    df[c] = pd.to_numeric(df[c], errors="coerce")
                adj.to_parquet(adir / f"{code}.parquet", index=False)
                df.to_parquet(path.with_suffix(".tmp"), index=False)
                path.with_suffix(".tmp").replace(path)
                done += 1
                break
            except Exception as e:  # noqa: BLE001 - connection resets are common: log in again and retry
                with open(log, "a") as fh:
                    fh.write(f"{code} attempt {attempt + 1}: {str(e)[:120]}\n")
                time.sleep(10 * (attempt + 1))
                try:
                    bs.logout()
                except Exception:  # noqa: BLE001
                    pass
                bs.login()
        else:
            failed += 1
        if (done + failed) % 25 == 0:
            with open(log, "a") as fh:
                fh.write(f"{date.today()} {done} done, {failed} failed\n")
    bs.logout()
    return done, failed


def yahoo_gaps(root: Path, listing: pd.DataFrame) -> set[str]:
    """Listed A-shares Yahoo lacks, or whose Yahoo history starts more than 30 days after listing."""
    stats = equity_dir(root) / "company_stats.parquet"
    if not stats.exists():
        return set(listing["code"])
    first = dict(pd.read_parquet(stats, columns=["symbol", "first_date"]).itertuples(index=False))
    out = set()
    for code, ipo in zip(listing["code"], listing["ipo_date"]):
        ex, num = code.split(".")
        f = first.get(f"{num}.SS" if ex == "sh" else f"{num}.SZ" if ex == "sz" else "")
        if f is None or pd.Timestamp(f) > pd.Timestamp(ipo) + pd.Timedelta(days=30):
            out.add(code)
    return out


def baostock_run(root: Path, workers: int = 3, everything: bool = False, log=print) -> pd.DataFrame:
    """Delisted A-shares (Yahoo has none) plus listed ones Yahoo lacks or starts late. Yahoo already covers
    5,181 of 5,224 listed A-shares from their listing day (2026-12-02), so fetching those again from BaoStock
    (20-70 s a stock from India) only duplicates; everything=True does it anyway, for verification."""
    from concurrent.futures import ProcessPoolExecutor
    listing = baostock_listing(root)
    if not everything:
        gaps = yahoo_gaps(root, listing[~listing["delisted"]])
        listing = listing[listing["delisted"] | listing["code"].isin(gaps)]
    listing = listing.sort_values(["delisted", "ipo_date"], ascending=[False, True])
    todo = [(c, s, e or None) for c, s, e in zip(listing["code"], listing["ipo_date"], listing["out_date"])
            if not (exchange_dir(root, "CHN") / "daily" / f"{c}.parquet").exists()]
    log(f"BaoStock: {len(listing)} A-shares selected ({int(listing['delisted'].sum())} delisted), {len(todo)} to fetch, {workers} sessions")
    chunks = [todo[i::workers] for i in range(workers)]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(_bs_worker, [(str(root), ch, i + 1) for i, ch in enumerate(chunks)]))
    log(f"BaoStock: {sum(d for d, _ in res)} stored, {sum(f for _, f in res)} failed")
    return listing


# ---------------------------------------------------------------- China: BaoStock quarterly financials
# Vendor-compiled from the companies' periodic reports (not a primary source); the user approved its use on
# 2026-12-10. One call per stock, table and quarter (about 1.3 s from India), so the job loops by quarter, newest
# first: if it stops early, the recent cross-sections are complete. pubDate (publication) and statDate are kept.

BS_FIN = {"profit": "query_profit_data", "balance": "query_balance_data", "cash_flow": "query_cash_flow_data",
          "operation": "query_operation_data", "growth": "query_growth_data", "dupont": "query_dupont_data"}
BS_FIN_SOURCE = "BaoStock (vendor-compiled from periodic reports; approved by the user 2026-12-10)"


def _bs_quiet(f):
    """baostock prints 'login success!' and the like; keep it out of the logs."""
    import contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        return f()


def _bs_fin_worker(args) -> dict:
    """One BaoStock session: one table and quarter for its share of codes. Rows (and a placeholder for a code
    with no data) go to a part file every 100 codes, so a restart resumes within the quarter."""
    root, table, y, q, codes, worker = args
    import socket
    import time
    import baostock as bs
    # baostock sets no timeout: a connection left dead by sleep or a network change would hang the session (and
    # the quarter) for good. With one, the call fails, and the retry logs in again on a fresh connection.
    socket.setdefaulttimeout(60)
    out = exchange_dir(root, "CHN") / "financials" / table
    part, log = out / f"{y}Q{q}.w{worker}.part.parquet", exchange_dir(root, "CHN") / f"fin_worker{worker}.log"
    have = pd.read_parquet(part) if part.exists() else pd.DataFrame()
    asked = set(have["code"]) if len(have) else set()
    fn, rows, failed, streak, calls = getattr(bs, BS_FIN[table]), [], 0, 0, 0

    def flush():
        nonlocal have, rows
        if rows:
            have = pd.concat([have, pd.DataFrame(rows).astype(str)], ignore_index=True)
            have.to_parquet(part.with_suffix(".tmp"), index=False)
            part.with_suffix(".tmp").replace(part)
            rows = []

    _bs_quiet(bs.login)
    for i, code in enumerate(c for c in codes if c not in asked):
        for attempt in range(3):
            try:
                calls += 1
                rs = fn(code=code, year=y, quarter=q)
                got = [dict(zip(rs.fields, r)) for r in bs_rows(rs)]
                rows.extend(got or [{"code": code, "_empty": "1"}])
                streak = 0
                break
            except Exception as e:  # noqa: BLE001 - connection resets are common: log in again and retry
                with open(log, "a") as fh:
                    fh.write(f"{table} {y}Q{q} {code} attempt {attempt + 1}: {str(e)[:120]}\n")
                time.sleep(10 * (attempt + 1))
                try:
                    _bs_quiet(bs.logout)
                except Exception:  # noqa: BLE001
                    pass
                _bs_quiet(bs.login)
        else:
            failed, streak = failed + 1, streak + 1
            if streak >= 10:  # ten codes in a row failed three times: possibly refused, so stop rather than push on
                flush()
                return {"failed": failed, "calls": calls, "stopped": True}
        if (i + 1) % 100 == 0:
            flush()
    flush()
    try:
        _bs_quiet(bs.logout)
    except Exception:  # noqa: BLE001
        pass
    return {"failed": failed, "calls": calls, "stopped": False}


def baostock_financials(root: Path, workers: int = 4, tables=None, first: int = 2007, log=print) -> int:
    """BaoStock quarterly financial tables for every A-share listed in the quarter, from 2007Q1 (BaoStock's
    first), newest quarter first; one file per table and quarter: financials/<table>/<year>Q<q>.parquet."""
    import socket
    import time
    from concurrent.futures import ProcessPoolExecutor
    from datetime import timedelta
    socket.setdefaulttimeout(120)  # see _bs_fin_worker; the listing reply is large, so allow longer
    listing = baostock_listing(root)
    ipo = pd.to_datetime(listing["ipo_date"], errors="coerce")
    out_date = pd.to_datetime(listing["out_date"], errors="coerce")  # empty for a listed stock
    today, due = date.today(), {1: (4, 30), 2: (8, 31), 3: (10, 31), 4: (4, 30)}  # report deadlines; Q4 next year
    quarters = [(y, q) for y in range(today.year, first - 1, -1) for q in (4, 3, 2, 1)
                if date(y + (q == 4), *due[q]) + timedelta(days=7) <= today]
    n = 0
    for table in tables or BS_FIN:
        out = exchange_dir(root, "CHN") / "financials" / table
        out.mkdir(parents=True, exist_ok=True)
        for y, q in quarters:
            final = out / f"{y}Q{q}.parquet"
            if final.exists():
                continue
            start, end = pd.Period(f"{y}Q{q}", "Q").start_time, pd.Period(f"{y}Q{q}", "Q").end_time
            # listed by four months after the quarter (a new listing still publishes that quarter's report)
            alive = (ipo <= end + pd.Timedelta(days=120)) & (out_date.isna() | (out_date >= start))
            codes = sorted(listing.loc[alive, "code"])
            t0 = time.time()
            with ProcessPoolExecutor(max_workers=workers) as ex:
                res = list(ex.map(_bs_fin_worker, [(str(root), table, y, q, codes[i::workers], i)
                                                   for i in range(workers)]))
            calls, failed = sum(r["calls"] for r in res), sum(r["failed"] for r in res)
            secs = time.time() - t0
            if any(r["stopped"] for r in res):
                log(f"BaoStock {table} {y}Q{q}: a session kept failing (possibly refused); stopping. See fin_worker*.log")
                return n
            if failed:
                log(f"BaoStock {table} {y}Q{q}: {failed} codes failed after retries; quarter left open for a rerun")
                continue
            parts = sorted(out.glob(f"{y}Q{q}.w*.part.parquet"))
            df = pd.concat([pd.read_parquet(p) for p in parts], ignore_index=True)
            if "_empty" in df:
                df = df[df["_empty"] != "1"].drop(columns="_empty")
            for c in df.columns.difference(["code", "pubDate", "statDate"]):
                df[c] = pd.to_numeric(df[c], errors="coerce")
            df = df.assign(source=BS_FIN_SOURCE).drop_duplicates(["code", "statDate"])
            df.to_parquet(final.with_suffix(".tmp"), index=False)
            final.with_suffix(".tmp").replace(final)
            for p in parts:
                p.unlink()
            n += 1
            log(f"BaoStock {table} {y}Q{q}: {len(df):,} of {len(codes):,} A-shares with data; "
                f"{calls:,} calls in {secs / 60:.0f} min ({calls / max(secs, 1):.2f}/s)")
    log(f"BaoStock financials: {n} table-quarters written")
    return n


# ---------------------------------------------------------------- Taiwan: FinMind for delisted stocks

FINMIND = "https://api.finmindtrade.com/api/v4/data"


def finmind_delisted(root: Path, pause: float = 13.0, log=print) -> int:
    """Daily prices of TWSE-delisted stocks from FinMind (free: 300 requests an hour, so 13 s apart). FinMind
    has recent delistings back to about 2012; older ones come back empty and stay covered by TWSE daily files."""
    import time
    d = twse_delisted(root)
    out_dir = exchange_dir(root, "TWN") / "finmind"
    out_dir.mkdir(parents=True, exist_ok=True)
    got = empty = 0
    for code, when in zip(d["Code"].astype(str), d["DelistingDate"].astype(str)):
        path = out_dir / f"{code}.parquet"
        if path.exists():
            continue
        r = requests.get(FINMIND, params={"dataset": "TaiwanStockPrice", "data_id": code, "start_date": "1990-01-01"},
                         headers=UA, timeout=90)
        rows = (r.json() or {}).get("data") or []
        pd.DataFrame(rows).assign(delisting_date=when).to_parquet(path, index=False)
        got, empty = got + bool(rows), empty + (not rows)
        if (got + empty) % 25 == 0:
            log(f"FinMind delisted: {got + empty}/{len(d)} asked, {got} with prices")
        time.sleep(pause)
    log(f"FinMind delisted: {got} with prices, {empty} empty (older delistings)")
    return got
