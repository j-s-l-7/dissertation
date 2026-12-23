"""End-of-day company prices straight from exchanges, for markets with no other company price source. Open-source
projects on GitHub document the endpoints; this is our own client, written after one probe request per endpoint.

  moex   Moscow Exchange ISS (iss.moex.com, keyless). Every trading day from 1997 on every share board: open, high,
         low, close, legal close, volume, value; securities list (ISIN, type) and MOEX's split register. Plain http:
         the https chain does not verify from here, and the ISS documentation uses http. Endpoints as used by
         github.com/timmson/moex-api and github.com/ITGlobal/MoexIssAPI.
  pse    Philippine Stock Exchange Edge (edge.pse.com.ph, keyless): the company directory, then each company's daily
         chart (open, high, low, close, traded value) from its first record. As used by github.com/enzoampil/fastquant.
         The directory lists listed companies only, so delisted Philippine companies are missing (survivorship).
  tsetmc Tehran Securities Exchange Technology Management Co. CDN API (cdn.tsetmc.com, keyless): each instrument's
         whole daily list (close, first, low, high, volume, value, trades) with the exchange's reference price for the
         previous close, so prices are adjusted for capital increases and dividends by chaining (as TWSE/BaoStock).
         Instrument codes, current and previous, from the symbol list in github.com/Glyphack/pytse-client
         (pytse_client/data/symbols_name.json at commit 9d6ea6f2, GPL-3.0; used as a list of facts, with its
         source recorded); shares only (ISIN IRO1 = Tehran Stock Exchange, IRO3 = Iran Fara Bourse).
  bvl    Bolsa de Valores de Lima data-on-demand API (dataondemand.bvl.com.pe, keyless, the exchange website's own
         API): the market list, then each local share's daily history (from 2012) with the exchange's previous close,
         so prices are chained like TWSE. As used by github.com/hneyra/javabvl and github.com/laparkaes/my_bvl.
  ngx    Nigerian Exchange daily price lists (doclib.ngxgroup.com, keyless): every trading day from mid-2014 a zip
         "Gainers and Price list for DD-MM-YYYY" whose PRICES PDF lists each traded equity's previous close, open,
         high, low, close, trades, volume and value. Text is read with macOS PDFKit (tools/pdftext.swift); columns by
         each file's own header row; closes chained with the published previous close. The library and file
         pattern are documented by github.com/HenryMorganDibie/deal-intelligence-agent (src/engines/ngx_archive.py).
  nasdaq Nasdaq's quote API (api.nasdaq.com, keyless): ten years of daily prices per US symbol, a second source
         for the Yahoo US company prices (cross-check, not a replacement). As used by tidyquant and OpenBB.

  python -m country_data eod download moex|pse       raw files under data/raw/<market>/ (resumable)
  python -m country_data eod build moex|pse          equity/eod_companies.parquet + prices/<ISO3>/<ISO3>:<code>.parquet

Prices are the exchange's raw closes. adj_close applies the exchange's own split register where it has one (MOEX);
dividends are not reinvested, so companies are marked unadjusted and kept out of total-return aggregates, as B3 is.
"""
from __future__ import annotations

import gzip
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

from country_data.filings.sec_earnings_docs import Throttle
from country_data.equity.prices import equity_dir, price_path
from country_data.core import paths

UA = {"User-Agent": "country-data-research-pipeline/0.1"}
COLUMNS = ["symbol", "iso3", "exchange", "exchange_name", "name", "currency", "exit_date", "source", "adjustment",
           "adjusted", "security_type", "listing_type", "sector", "industry", "size", "status"]
PRICE_COLS = ["symbol", "date", "open", "high", "low", "close", "adj_close", "volume", "available_from"]


def raw(root: Path, market: str) -> Path:
    d = Path(root) / "raw" / market
    d.mkdir(parents=True, exist_ok=True)
    return d


def companies_path(root: Path) -> Path:
    return equity_dir(root) / "eod_companies.parquet"


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(obj, fh)
    tmp.replace(path)


def _read_json(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def _get(session: requests.Session, throttle: Throttle, url: str, method: str = "GET", tries: int = 4, **kw):
    for attempt in range(1, tries + 1):
        throttle.wait()
        try:
            r = session.request(method, url, headers=UA, timeout=90, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == tries:
                raise
            time.sleep(10 * attempt)


# ---------------------------------------------------------------- Moscow Exchange (ISS)

MOEX = "http://iss.moex.com/iss"
MOEX_COLS = ("BOARDID,TRADEDATE,SHORTNAME,SECID,NUMTRADES,VALUE,OPEN,LOW,HIGH,LEGALCLOSEPRICE,WAPRICE,CLOSE,VOLUME,"
             "MARKETPRICE3,CURRENCYID")
MOEX_FIRST = date(1997, 1, 1)
# Boards that are not the security's ordinary market: odd lots, dark pool and negotiated / repo deals
MOEX_SKIP = re.compile(r"^(SMAL|EQDP|TQDP|PS|RP|LIQ|SPEQ|TQTE|EQTE)")
# Ordinary-market preference when a security trades on several boards the same day (T+ boards from 2013 first)
MOEX_ORDER = ["TQBR", "TQBS", "TQNL", "TQNE", "TQLV", "TQDE", "TQTD", "EQBR", "EQBS", "EQNL", "EQNE", "EQLV", "EQDE"]
MSK = ZoneInfo("Europe/Moscow")


def _moex_final(path: Path, day: date) -> bool:
    """A stored day is final once it was fetched after 06:00 Moscow time the next day (the evening session ends
    23:50 MSK); a day fetched earlier may be empty or partial and is fetched again."""
    after = datetime(day.year, day.month, day.day, 6, tzinfo=MSK) + timedelta(days=1)
    return path.stat().st_mtime >= after.timestamp()


def moex_download(root: Path, first: date = MOEX_FIRST, last: date | None = None, rate: float = 3.0,
                  log=print) -> dict:
    """One gzipped JSON per calendar day (empty days too, so a rerun skips them once final), all share boards, every
    page. Days run to yesterday in Moscow, not on this machine's clock."""
    d = raw(root, "moex") / "history"
    last = last or datetime.now(MSK).date() - timedelta(days=1)
    s, thr = requests.Session(), Throttle(rate)
    day, n_new, n_rows = first, 0, 0
    while day <= last:
        path = d / f"{day:%Y}" / f"{day.isoformat()}.json.gz"
        if not path.exists() or not _moex_final(path, day):
            rows, start, cols = [], 0, None
            while True:
                j = _get(s, thr, f"{MOEX}/history/engines/stock/markets/shares/securities.json",
                         params={"date": day.isoformat(), "start": start, "iss.meta": "off",
                                 "history.columns": MOEX_COLS}).json()
                cols = j["history"]["columns"]
                page = j["history"]["data"]
                total = j["history.cursor"]["data"][0][1] if j.get("history.cursor", {}).get("data") else len(page)
                rows += page
                start += len(page)
                if not page or start >= total:
                    break
            _write_json(path, {"columns": cols, "data": rows})
            n_new += 1
            n_rows += len(rows)
            if n_new % 250 == 0:
                log(f"  MOEX {day}: {n_new:,} days fetched, {n_rows:,} rows")
        day += timedelta(days=1)
    # securities list (ISIN, type) and the split register: small, refreshed every run
    sec, start = [], 0
    while True:
        j = _get(s, thr, f"{MOEX}/securities.json", params={
            "engine": "stock", "market": "shares", "start": start, "iss.meta": "off",
            "securities.columns": "secid,shortname,name,isin,type,group,is_traded,primary_boardid"}).json()
        page = j["securities"]["data"]
        sec += page
        start += len(page)
        if not page:
            break
    _write_json(raw(root, "moex") / "securities.json.gz", {"columns": j["securities"]["columns"], "data": sec})
    j = _get(s, thr, f"{MOEX}/statistics/engines/stock/splits.json", params={"iss.meta": "off"}).json()
    _write_json(raw(root, "moex") / "splits.json.gz", j["splits"])
    log(f"MOEX: {n_new:,} new days ({n_rows:,} rows), {len(sec):,} securities, {len(j['splits']['data'])} splits")
    return {"days": n_new, "rows": n_rows, "securities": len(sec)}


def moex_history(root: Path) -> pd.DataFrame:
    frames = []
    for p in sorted((raw(root, "moex") / "history").rglob("*.json.gz")):
        j = _read_json(p)
        if j["data"]:
            frames.append(pd.DataFrame(j["data"], columns=j["columns"]))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def moex_build(root: Path, log=print) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    h = moex_history(root)
    h = h[~h["BOARDID"].str.match(MOEX_SKIP) & h["CURRENCYID"].fillna("SUR").isin(["SUR", "RUB"])]
    h = h[h["CLOSE"].notna() & (h["CLOSE"] > 0)].copy()
    # the ruble was redenominated 1,000:1 on 1 Jan 1998 and the ISS keeps earlier quotes in old rubles (e.g. one share
    # 1,200 on 1997-12-30, 1.24 on 1998-01-06): restate them in new rubles so the series has no false x0.001 step
    old = pd.to_datetime(h["TRADEDATE"]) < pd.Timestamp("1998-01-01")
    for c in ("OPEN", "HIGH", "LOW", "CLOSE", "LEGALCLOSEPRICE", "WAPRICE", "MARKETPRICE3"):
        if c in h:
            h.loc[old, c] = pd.to_numeric(h.loc[old, c], errors="coerce") / 1000.0
    rank = {b: i for i, b in enumerate(MOEX_ORDER)}
    h = h.assign(_r=h["BOARDID"].map(rank).fillna(len(rank))).sort_values(["SECID", "TRADEDATE", "_r"])
    h = h.drop_duplicates(["SECID", "TRADEDATE"])  # one ordinary-market row per security and day
    s = _read_json(raw(root, "moex") / "securities.json.gz")
    sec = pd.DataFrame(s["data"], columns=s["columns"])
    sec = sec[sec["type"].isin(["common_share", "preferred_share", "depositary_receipt"])]
    # before about 2003 the ISS keyed securities by ISIN; the securities list maps an ISIN to today's ticker
    by_isin = dict(zip(sec["isin"], sec["secid"]))
    h["code"] = h["SECID"].map(lambda c: by_isin.get(c, c))
    h = h[h["code"].isin(set(sec["secid"]))]  # shares and DRs only (bonds, funds and ETFs trade on other boards)
    h = h.sort_values(["code", "TRADEDATE", "_r"]).drop_duplicates(["code", "TRADEDATE"])
    sp = _read_json(raw(root, "moex") / "splits.json.gz")
    splits = pd.DataFrame(sp["data"], columns=sp["columns"])
    meta = sec.drop_duplicates("secid").set_index("secid")
    last_day = h["TRADEDATE"].max()
    recent = pd.Timestamp(last_day) - pd.Timedelta(days=14)
    rows, prices = [], {}
    for code, g in h.groupby("code", sort=False):
        g = g.sort_values("TRADEDATE")
        dates = pd.to_datetime(g["TRADEDATE"])
        close = g["CLOSE"].to_numpy(float)
        factor = np.ones(len(g))
        for sp_row in splits[splits["secid"] == code].itertuples():
            ratio = float(sp_row.after) / float(sp_row.before)  # shares after per share before
            factor[dates.to_numpy() < np.datetime64(sp_row.tradedate)] /= ratio
        sym = f"RUS:{code}"
        prices[sym] = pd.DataFrame({
            "symbol": sym, "date": dates.dt.strftime("%Y-%m-%d"), "open": g["OPEN"].to_numpy(float),
            "high": g["HIGH"].to_numpy(float), "low": g["LOW"].to_numpy(float), "close": close,
            "adj_close": close * factor, "volume": g["VOLUME"].to_numpy(float),
            "available_from": dates.dt.strftime("%Y-%m-%d")})[PRICE_COLS]
        m = meta.loc[code]
        listed = dates.iloc[-1] >= recent
        rows.append({"symbol": sym, "iso3": "RUS", "exchange": "MOEX", "exchange_name": "Moscow Exchange",
                     "name": m["name"] or m["shortname"], "currency": "RUB",
                     "exit_date": None if listed else dates.iloc[-1].strftime("%Y-%m-%d"), "source": "MOEX ISS",
                     "adjustment": "Raw closes; splits from the MOEX split register; dividends not reinvested",
                     "adjusted": False,
                     "security_type": {"common_share": "Common", "preferred_share": "Preferred",
                                       "depositary_receipt": "Depositary receipt"}[m["type"]],
                     "listing_type": "primary", "sector": "Unclassified", "industry": "Unclassified",
                     "size": "Unknown size", "status": "Listed" if listed else "Delisted"})
    log(f"MOEX build: {len(rows):,} securities ({sum(r['status'] == 'Listed' for r in rows):,} trading in the last "
        f"two weeks), {sum(len(p) for p in prices.values()):,} daily rows from {h['TRADEDATE'].min()}")
    return rows, prices


# ---------------------------------------------------------------- Philippine Stock Exchange (Edge)

PSE = "https://edge.pse.com.ph"
_PSE_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_PSE_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_PSE_IDS = re.compile(r"cmDetail\('(\d+)','(\d+)'\)")


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def pse_directory(session: requests.Session, throttle: Throttle) -> pd.DataFrame:
    rows, page = [], 1
    while True:
        r = _get(session, throttle, f"{PSE}/companyDirectory/search.ax", method="POST", data={
            "pageNo": str(page), "companyId": "", "keyword": "", "sortType": "", "dateSortType": "DESC",
            "cmpySortType": "ASC", "symbolSortType": "ASC", "sector": "ALL", "subsector": "ALL"})
        new = 0
        for tr in _PSE_ROW.findall(r.text):
            ids = _PSE_IDS.search(tr)
            cells = [_text(c) for c in _PSE_CELL.findall(tr)]
            if ids and len(cells) >= 5:
                rows.append({"cmpy_id": int(ids.group(1)), "security_id": int(ids.group(2)), "name": cells[0],
                             "symbol": cells[1], "sector": cells[2], "subsector": cells[3], "listed": cells[4]})
                new += 1
        if new == 0 or page > 50:
            break
        page += 1
    return pd.DataFrame(rows).drop_duplicates(["cmpy_id", "security_id"])


def pse_download(root: Path, rate: float = 1.0, log=print) -> dict:
    """The directory, then every company's whole daily chart (re-fetched each run: one request per company)."""
    d = raw(root, "pse")
    s, thr = requests.Session(), Throttle(rate)
    co = pse_directory(s, thr)
    co.to_csv(d / "directory.csv", index=False)
    end = date.today().strftime("%m-%d-%Y")
    ok = 0
    for r in co.itertuples():
        try:
            j = _get(s, thr, f"{PSE}/common/DisclosureCht.ax", method="POST", json={
                "cmpy_id": r.cmpy_id, "security_id": r.security_id, "startDate": "01-01-1970", "endDate": end}).json()
        except (requests.RequestException, ValueError) as e:
            log(f"  PSE {r.symbol}: {type(e).__name__}")
            continue
        _write_json(d / "charts" / f"{r.cmpy_id}_{r.security_id}.json.gz", j.get("chartData", []))
        ok += 1
    log(f"PSE: {len(co):,} listed companies in the directory, {ok:,} charts stored")
    return {"companies": len(co), "charts": ok}


def pse_build(root: Path, log=print) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    d = raw(root, "pse")
    co = pd.read_csv(d / "directory.csv")
    rows, prices = [], {}
    for r in co.itertuples():
        p = d / "charts" / f"{r.cmpy_id}_{r.security_id}.json.gz"
        if not p.exists():
            continue
        c = pd.DataFrame(_read_json(p))
        if c.empty:
            continue
        c["date"] = pd.to_datetime(c["CHART_DATE"], format="%b %d, %Y %H:%M:%S")
        c = c[c["CLOSE"] > 0].sort_values("date").drop_duplicates("date", keep="last")
        sym = f"PHL:{r.symbol}"
        ds = c["date"].dt.strftime("%Y-%m-%d")
        prices[sym] = pd.DataFrame({
            "symbol": sym, "date": ds, "open": c["OPEN"].astype(float), "high": c["HIGH"].astype(float),
            "low": c["LOW"].astype(float), "close": c["CLOSE"].astype(float), "adj_close": c["CLOSE"].astype(float),
            "volume": np.nan, "available_from": ds})[PRICE_COLS]  # Edge gives traded value, not volume
        rows.append({"symbol": sym, "iso3": "PHL", "exchange": "PSE", "exchange_name": "Philippine Stock Exchange",
                     "name": r.name, "currency": "PHP", "exit_date": None, "source": "PSE Edge",
                     "adjustment": "Raw closes (Edge chart data; no corporate-action adjustment)", "adjusted": False,
                     "security_type": "Common", "listing_type": "primary", "sector": str(r.sector), "industry": str(r.subsector),
                     "size": "Unknown size", "status": "Listed"})
    log(f"PSE build: {len(rows):,} companies, {sum(len(p) for p in prices.values()):,} daily rows")
    return rows, prices


# ---------------------------------------------------------------- Tehran (TSETMC)

TSETMC = "https://cdn.tsetmc.com/api"
TSE_SYMBOLS = ("https://raw.githubusercontent.com/Glyphack/pytse-client/9d6ea6f2a620ecbe827629b47a19ef88a83d1876/"
               "pytse_client/data/symbols_name.json")


def tsetmc_download(root: Path, rate: float = 1.0, log=print) -> dict:
    """The pinned symbol list, then every share's whole daily list under each of its instrument codes."""
    d = raw(root, "tsetmc")
    s, thr = requests.Session(), Throttle(rate)
    sym_path = d / "symbols_name.json"
    if not sym_path.exists():
        sym_path.write_bytes(_get(s, thr, TSE_SYMBOLS).content)
    symbols = json.loads(sym_path.read_text())
    shares = {k: v for k, v in symbols.items() if str(v.get("code", "")).startswith(("IRO1", "IRO3"))}
    codes = sorted({c for v in shares.values() for c in [v["index"], *v.get("old", [])]})
    ok = failed = 0
    for i, code in enumerate(codes):
        path = d / "daily" / f"{code}.json.gz"
        if path.exists() and (time.time() - path.stat().st_mtime) < 20 * 3600:
            ok += 1
            continue
        try:
            j = _get(s, thr, f"{TSETMC}/ClosingPrice/GetClosingPriceDailyList/{code}/0", tries=5).json()
        except (requests.RequestException, ValueError) as e:
            failed += 1
            log(f"  TSETMC {code}: {type(e).__name__}")
            continue
        _write_json(path, j.get("closingPriceDaily", []))
        ok += 1
        if (i + 1) % 100 == 0:
            log(f"  TSETMC {i + 1:,}/{len(codes):,} instrument codes")
    log(f"TSETMC: {len(shares):,} shares, {len(codes):,} instrument codes, {ok:,} stored, {failed} failed")
    return {"shares": len(shares), "codes": len(codes), "stored": ok, "failed": failed}


def tsetmc_build(root: Path, log=print) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    from country_data.equity.delisted import chain
    d = raw(root, "tsetmc")
    symbols = json.loads((d / "symbols_name.json").read_text())
    rows, prices = [], {}
    recent = None
    for name, v in symbols.items():
        isin = str(v.get("code", ""))
        if not isin.startswith(("IRO1", "IRO3")):
            continue
        parts = []
        for code in [*v.get("old", []), v["index"]]:  # previous codes first; the current code wins on shared days
            p = d / "daily" / f"{code}.json.gz"
            if p.exists():
                parts.append(pd.DataFrame(_read_json(p)).assign(code=str(code)))
        if not parts or all(x.empty for x in parts):
            continue
        g = pd.concat([x for x in parts if not x.empty], ignore_index=True)
        g = g.drop_duplicates("dEven", keep="last").sort_values("dEven")
        g = g[g["pClosing"] > 0]
        if g.empty:
            continue
        g = g[g["zTotTran"] > 0]  # days with trades only (a halted share keeps a stale close)
        if g.empty:
            continue
        # A new instrument code starts with placeholder rows (1,000 rials, no trades), so the reference price on its
        # first trade is the placeholder, not the old code's last close (found 2026-12-08: 17 false 11-62x jumps).
        # There, chain from the old code's last close; a step beyond +-50% is left out (Tehran's daily limits are a
        # few percent), so the adjusted series shows no change that day.
        close, ref = g["pClosing"].to_numpy(float), g["priceYesterday"].to_numpy(float).copy()
        switch = (g["code"] != g["code"].shift()).to_numpy(copy=True)
        switch[0] = False
        prev = np.r_[np.nan, close[:-1]]
        ok = (close / prev > 2 / 3) & (close / prev < 1.5)
        ref[switch] = np.where(ok[switch], prev[switch], np.nan)
        g = g.assign(adj=chain(close, ref))
        dates = pd.to_datetime(g["dEven"].astype(int).astype(str), format="%Y%m%d")
        sym = f"IRN:{isin}"
        ds = dates.dt.strftime("%Y-%m-%d")
        prices[sym] = pd.DataFrame({
            "symbol": sym, "date": ds, "open": g["priceFirst"].astype(float), "high": g["priceMax"].astype(float),
            "low": g["priceMin"].astype(float), "close": g["pClosing"].astype(float), "adj_close": g["adj"],
            "volume": g["qTotTran5J"].astype(float), "available_from": ds})[PRICE_COLS]
        recent = max(recent or dates.iloc[-1], dates.iloc[-1])
        rows.append({"symbol": sym, "iso3": "IRN", "exchange": "TSE" if isin.startswith("IRO1") else "IFB",
                     "exchange_name": "Tehran Stock Exchange" if isin.startswith("IRO1") else "Iran Fara Bourse",
                     "name": f"{v.get('name', name)} ({name})", "currency": "IRR", "exit_date": dates.iloc[-1],
                     "source": "TSETMC", "adjustment": "Exchange reference prices (capital increases, dividends)",
                     "adjusted": True, "security_type": "Common", "listing_type": "primary", "sector": "Unclassified",
                     "industry": "Unclassified", "size": "Unknown size", "status": None})
    cut = (recent or pd.Timestamp.today()) - pd.Timedelta(days=60)  # long halts are common in Tehran
    for r in rows:
        listed = r["exit_date"] >= cut
        r["status"] = "Listed" if listed else "Delisted"
        r["exit_date"] = None if listed else r["exit_date"].strftime("%Y-%m-%d")
    log(f"TSETMC build: {len(rows):,} shares ({sum(r['status'] == 'Listed' for r in rows):,} traded in the last 60 "
        f"days), {sum(len(p) for p in prices.values()):,} daily rows")
    return rows, prices


# ---------------------------------------------------------------- Lima (BVL)

BVL = "https://dataondemand.bvl.com.pe/v1"


def bvl_download(root: Path, rate: float = 1.0, log=print) -> dict:
    d = raw(root, "bvl")
    s, thr = requests.Session(), Throttle(rate)
    market = _get(s, thr, f"{BVL}/stock-quote/market", method="POST",
                  json={"sector": "", "isToday": False, "companyCode": "", "inputCompany": ""}).json()["content"]
    _write_json(d / "market.json.gz", market)
    local = [m for m in market if m.get("companyCode") not in (None, "", "XXX")]
    end, ok = date.today().isoformat(), 0
    for m in local:
        try:
            j = _get(s, thr, f"{BVL}/issuers/stock/{m['nemonico']}", params={"startDate": "1990-01-01", "endDate": end}).json()
        except (requests.RequestException, ValueError) as e:
            log(f"  BVL {m['nemonico']}: {type(e).__name__}")
            continue
        _write_json(d / "history" / f"{m['nemonico']}.json.gz", j)
        ok += 1
    log(f"BVL: {len(market):,} instruments listed, {len(local):,} local, {ok:,} histories stored")
    return {"instruments": len(market), "local": len(local), "stored": ok}


# From this day the exchange's `yesterdayClose` is unreliable: before it, 1,426 of its 1,453 adjustments lowered the
# previous close, as dividends do; since then 175 of 388 raise it (e.g. SCCO 2026-11-17: 194.43 for a close of 157.21).
BVL_REFERENCE_BROKE = "2026-04-27"
CONSOLIDATION = 1.9  # a reference this many times the previous close (or 1/1.9 of it) is a share split or consolidation


def bvl_reference(dates: pd.Series, close: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """The previous-close reference to adjust Lima's prices with. The exchange's own is used when it lowers the last
    traded close (a dividend) or changes it as a split or consolidation would. The last traded close is used instead
    when there is no reference (first trade after weeks without one: the price move is real), when the reference is
    a little higher (no dividend does that), and for every small change since BVL_REFERENCE_BROKE. Dividends paid
    since then are therefore not taken out of the return."""
    close, ref = np.asarray(close, dtype=float), np.asarray(ref, dtype=float)
    prev = np.concatenate([[np.nan], close[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = ref / prev
        big = (ratio >= CONSOLIDATION) | (ratio <= 1 / CONSOLIDATION)
        broke = pd.to_datetime(dates).to_numpy() >= np.datetime64(BVL_REFERENCE_BROKE)
        trusted = (ref > 0) & (big | ((ratio <= 1) & ~broke))
    return np.where(trusted, ref, prev)


def bvl_build(root: Path, log=print) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    from country_data.equity.delisted import chain
    d = raw(root, "bvl")
    market = {m["nemonico"]: m for m in _read_json(d / "market.json.gz")}
    rows, prices = [], {}
    for p in sorted((d / "history").glob("*.json.gz")):
        h = pd.DataFrame(_read_json(p))
        if h.empty:
            continue
        h = h[h["close"] > 0].sort_values("date").drop_duplicates("date", keep="last")  # days with trades
        if h.empty:
            continue
        code = p.name.removesuffix(".json.gz")
        m = market.get(code, {})
        adj = chain(h["close"].to_numpy(float), bvl_reference(h["date"], h["close"], h["yesterdayClose"]))
        sym = f"PER:{code}"
        prices[sym] = pd.DataFrame({
            "symbol": sym, "date": h["date"], "open": h["open"].astype(float), "high": h["high"].astype(float),
            "low": h["low"].astype(float), "close": h["close"].astype(float), "adj_close": adj,
            "volume": h["quantityNegotiated"].astype(float), "available_from": h["date"]})[PRICE_COLS]
        last = pd.Timestamp(h["date"].iloc[-1])
        listed = last >= pd.Timestamp(date.today()) - pd.Timedelta(days=120)  # Lima shares often go weeks untraded
        rows.append({"symbol": sym, "iso3": "PER", "exchange": "BVL", "exchange_name": "Bolsa de Valores de Lima",
                     "name": m.get("companyName") or code,
                     "currency": "USD" if str(h["currencySymbol"].iloc[-1]).strip().startswith("$") else "PEN",
                     "exit_date": None if listed else last.strftime("%Y-%m-%d"), "source": "BVL data on demand",
                     "adjustment": "Exchange previous-close references (dividends, splits)", "adjusted": True,
                     "security_type": "Common", "listing_type": "primary", "sector": str(m.get("segment", "")),
                     "industry": "Unclassified", "size": "Unknown size", "status": "Listed" if listed else "Delisted"})
    log(f"BVL build: {len(rows):,} local shares, {sum(len(p) for p in prices.values()):,} daily rows")
    return rows, prices


# ---------------------------------------------------------------- Nigeria (NGX daily price lists)

NGX = "https://doclib.ngxgroup.com"
NGX_LIST = NGX + "/_api/Web/Lists/GetByTitle('DownloadsContent')/items?$select=FileRef,ID&$orderby=ID&$top=5000"
_NGX_ZIP = re.compile(r"price list for\s*(\d{1,2})-(\d{1,2})-(\d{4})\.zip$", re.I)
NGX_RENAMES = {"GUARANTY": "GTCO", "ACCESS": "ACCESSCORP", "FBNH": "FIRSTHOLDCO", "STERLNBANK": "STERLINGNG"}
PDFTEXT = paths.TOOLS_BIN / "pdftext"


def ngx_download(root: Path, rate: float = 1.0, log=print) -> dict:
    """Page the library's file list, then fetch every daily price-list zip not yet stored."""
    import urllib.parse
    d = raw(root, "ngx")
    s, thr = requests.Session(), Throttle(rate)
    refs, url = [], NGX_LIST
    while url:
        text = _get(s, thr, url).text
        refs += re.findall(r"<d:FileRef>([^<]*)</d:FileRef>", text)
        nxt = re.search(r'<link rel="next" href="([^"]+)"', text)
        url = nxt.group(1).replace("&amp;", "&") if nxt else None
    days = {}
    for ref in refs:
        m = _NGX_ZIP.search(ref)
        if m:
            try:
                days.setdefault(date(int(m.group(3)), int(m.group(2)), int(m.group(1))), ref)
            except ValueError:
                pass
    ok = new = 0
    for day, ref in sorted(days.items()):
        path = d / "zips" / f"{day.isoformat()}.zip"
        if path.exists():
            ok += 1
            continue
        try:
            r = _get(s, thr, NGX + urllib.parse.quote(ref))
        except requests.RequestException as e:
            log(f"  NGX {day}: {type(e).__name__}")
            continue
        if r.content[:4] != b"PK\x03\x04":  # an error page answered 200: not stored, so the next run asks again
            log(f"  NGX {day}: reply is not a zip ({len(r.content):,} bytes)")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(r.content)
        tmp.replace(path)
        ok += 1
        new += 1
        if new % 250 == 0:
            log(f"  NGX {day}: {new:,} zips fetched")
    try:
        eq = _get(s, thr, NGX + "/REST/api/statistics/equities/?market=&sector=&orderby=&pageSize=300&pageNo=0").json()
        _write_json(d / "equities.json.gz", eq)
    except (requests.RequestException, ValueError):
        pass
    log(f"NGX: {len(refs):,} library files, {len(days):,} daily price lists, {ok:,} stored ({new:,} new)")
    return {"files": len(refs), "days": len(days), "stored": ok}


def _ngx_num(tok: str) -> float:
    tok = tok.replace(",", "")
    try:
        return float(tok)
    except ValueError:
        return float("nan")


def ngx_parse(text: str, day: date) -> list[dict]:
    """Rows of one PRICES list: S/N, symbol, then the header's columns ("-" = no value). The close is sometimes printed
    glued to the change ("93.00-"); a dash after a digit is split off before counting columns."""
    cols, out = [], []
    for line in text.splitlines():
        line = line.strip()
        h = re.match(r"^S/N\s+COMPANY\s+(.*)$", line, re.I)
        if h:
            cols = h.group(1).upper().split()
            continue
        if not cols or "CLOSE" not in cols or not line[:1].isdigit():
            continue
        tok = re.sub(r"(?<=\d)-(?=\s|$)", " -", line).split()
        if len(tok) != len(cols) + 2 or not tok[0].isdigit():
            continue
        v = dict(zip(cols, tok[2:]))
        close = _ngx_num(v["CLOSE"])
        if not close > 0:
            continue
        sym = NGX_RENAMES.get(tok[1].upper(), tok[1].upper())
        out.append({"symbol": sym, "date": day.isoformat(), "pclose": _ngx_num(v.get("PCLOSE", "-")),
                    "open": _ngx_num(v.get("OPEN", "-")), "high": _ngx_num(v.get("HIGH", "-")),
                    "low": _ngx_num(v.get("LOW", "-")), "close": close, "trades": _ngx_num(v.get("TRADES", "-")),
                    "volume": _ngx_num(v.get("VOLUME", "-")), "value": _ngx_num(v.get("VALUE", "-"))})
    return out


def ngx_rows(root: Path, log=print) -> pd.DataFrame:
    """Parse every stored zip once (cached per zip as JSON beside it)."""
    import subprocess
    import tempfile
    import zipfile
    d = raw(root, "ngx")
    out = []
    zips = sorted((d / "zips").glob("*.zip"))
    for i, z in enumerate(zips):
        cache = d / "parsed" / f"{z.stem}.json.gz"
        if cache.exists() and cache.stat().st_mtime >= z.stat().st_mtime:
            out += _read_json(cache)
            continue
        if not PDFTEXT.exists():
            raise FileNotFoundError(f"{PDFTEXT} not found: build it from tools/pdftext.swift before parsing NGX lists")
        day = date.fromisoformat(z.stem)
        rows: list[dict] = []
        try:
            with zipfile.ZipFile(z) as zf, tempfile.TemporaryDirectory() as tmp:
                pdfs = [n for n in zf.namelist() if n.lower().endswith(".pdf")]
                pdfs.sort(key=lambda n: "price" not in n.lower())  # the PRICES list first
                for n in pdfs:
                    path = Path(tmp) / Path(n).name
                    path.write_bytes(zf.read(n))
                    text = subprocess.run([str(PDFTEXT), str(path)], capture_output=True, text=True, timeout=120).stdout
                    if re.search(r"PRICES FOR EQUITY SECURITIES TRADED", text, re.I):
                        rows = ngx_parse(text, day)
                        if rows:
                            break
        except (zipfile.BadZipFile, OSError, subprocess.SubprocessError) as e:
            log(f"  NGX {z.stem}: {type(e).__name__}")  # not cached: the next build parses this day again
        else:
            _write_json(cache, rows)
        out += rows
        if (i + 1) % 500 == 0:
            log(f"  NGX parsed {i + 1:,}/{len(zips):,} days")
    return pd.DataFrame(out)


def ngx_build(root: Path, log=print) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    from country_data.equity.delisted import chain
    d = raw(root, "ngx")
    h = ngx_rows(root, log=log)
    if h.empty:
        log("NGX build: no price rows parsed")
        return [], {}
    names = {}
    if (d / "equities.json.gz").exists():
        for e in _read_json(d / "equities.json.gz"):
            names[str(e.get("Symbol", "")).upper()] = e.get("Company2") or e.get("CompanyName") or e.get("Symbol")
    last_day = pd.Timestamp(h["date"].max())
    rows, prices = [], {}
    for code, g in h.groupby("symbol"):
        g = g.sort_values("date").drop_duplicates("date", keep="last")
        adj = chain(g["close"].to_numpy(float), g["pclose"].to_numpy(float))
        sym = f"NGA:{code}"
        prices[sym] = pd.DataFrame({
            "symbol": sym, "date": g["date"], "open": g["open"], "high": g["high"], "low": g["low"],
            "close": g["close"], "adj_close": adj, "volume": g["volume"], "available_from": g["date"]})[PRICE_COLS]
        last = pd.Timestamp(g["date"].iloc[-1])
        listed = code in names or last >= last_day - pd.Timedelta(days=60)
        rows.append({"symbol": sym, "iso3": "NGA", "exchange": "NGX", "exchange_name": "Nigerian Exchange",
                     "name": names.get(code, code), "currency": "NGN",
                     "exit_date": None if listed else last.strftime("%Y-%m-%d"), "source": "NGX daily price lists",
                     "adjustment": "Published previous closes (bonus issues, splits; cash dividends where reflected)",
                     "adjusted": True, "security_type": "Common", "listing_type": "primary", "sector": "Unclassified",
                     "industry": "Unclassified", "size": "Unknown size", "status": "Listed" if listed else "Delisted"})
    log(f"NGX build: {len(rows):,} equities, {sum(len(p) for p in prices.values()):,} daily rows "
        f"from {h['date'].min() if len(h) else '-'}")
    return rows, prices


# ---------------------------------------------------------------- Nasdaq (second source for US prices)

NASDAQ = "https://api.nasdaq.com/api/quote/{}/historical"


def nasdaq_download(root: Path, rate: float = 2.0, log=print) -> dict:
    """Ten years of daily prices for each US symbol in the company universe; refreshed after 7 days."""
    d = raw(root, "nasdaq")
    u = pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol", "iso3"])
    syms = sorted(u.loc[u["iso3"] == "USA", "symbol"])
    s, thr = requests.Session(), Throttle(rate)
    start = (date.today() - timedelta(days=3660)).isoformat()
    ok = missing = 0
    for i, sym in enumerate(syms):
        path = d / f"{sym.replace('/', '_')}.json.gz"
        if path.exists() and time.time() - path.stat().st_mtime < 7 * 86400:
            ok += 1
            continue
        q = sym.replace("-", ".")  # Yahoo BRK-B -> Nasdaq BRK.B
        try:
            j = _get(s, thr, NASDAQ.format(q), params={"assetclass": "stocks", "fromdate": start,
                                                       "todate": date.today().isoformat(), "limit": "9999"}).json()
        except (requests.RequestException, ValueError) as e:
            log(f"  Nasdaq {sym}: {type(e).__name__}")
            continue
        rows = ((j.get("data") or {}).get("tradesTable") or {}).get("rows") or []
        if not rows:
            missing += 1
        _write_json(path, rows)
        ok += 1
        if (i + 1) % 500 == 0:
            log(f"  Nasdaq {i + 1:,}/{len(syms):,} symbols ({missing} without rows)")
    log(f"Nasdaq: {len(syms):,} US symbols, {ok:,} stored, {missing:,} without rows")
    return {"symbols": len(syms), "stored": ok, "missing": missing}


def nasdaq_table(root: Path) -> pd.DataFrame:
    """All stored Nasdaq rows as symbol, date, open, high, low, close, volume (numbers parsed from '$1,234.50')."""
    num = lambda c: pd.to_numeric(c.astype(str).str.replace(r"[$,]", "", regex=True), errors="coerce")  # noqa: E731
    frames = []
    for p in sorted(raw(root, "nasdaq").glob("*.json.gz")):
        r = pd.DataFrame(_read_json(p))
        if r.empty:
            continue
        frames.append(pd.DataFrame({"symbol": p.name.removesuffix(".json.gz"),
                                    "date": pd.to_datetime(r["date"], format="%m/%d/%Y").dt.strftime("%Y-%m-%d"),
                                    "open": num(r["open"]), "high": num(r["high"]), "low": num(r["low"]),
                                    "close": num(r["close"]), "volume": num(r["volume"])}))
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if len(out):
        out.to_parquet(equity_dir(root) / "exchange" / "USA" / "nasdaq_daily.parquet", index=False)
    return out


# ---------------------------------------------------------------- store

DOWNLOAD = {"moex": moex_download, "pse": pse_download, "tsetmc": tsetmc_download, "bvl": bvl_download,
            "nasdaq": nasdaq_download, "ngx": ngx_download}
BUILD = {"moex": ("RUS", moex_build), "pse": ("PHL", pse_build), "tsetmc": ("IRN", tsetmc_build), "bvl": ("PER", bvl_build),
         "ngx": ("NGA", ngx_build)}


def build(root: Path, markets: list[str], log=print) -> pd.DataFrame:
    """Write each market's price files and replace its rows in eod_companies.parquet (other markets kept)."""
    import fcntl
    root = Path(root)
    path = companies_path(root)
    lock = open(path.with_suffix(".lock"), "w")  # builds of different markets may run at once: one writer at a time
    fcntl.flock(lock, fcntl.LOCK_EX)
    table = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=COLUMNS)
    for m in markets:
        iso3, fn = BUILD[m]
        rows, prices = fn(root, log=log)
        if not prices:  # a failed parse or download must not wipe the market's stored files
            log(f"{m}: nothing built; stored price files and companies kept")
            continue
        for sym, p in prices.items():
            out = price_path(root, iso3, sym)
            out.parent.mkdir(parents=True, exist_ok=True)
            p.to_parquet(out, index=False)
        keep = {price_path(root, iso3, sym).name for sym in prices}
        for old in price_path(root, iso3, f"{iso3}:x").parent.glob(f"{iso3}:*.parquet"):
            if old.name not in keep:  # this adapter is the only writer of <ISO3>:* files for its market
                old.unlink()
        table = pd.concat([table[table["iso3"] != iso3], pd.DataFrame(rows, columns=COLUMNS)], ignore_index=True)
    table.to_parquet(path, index=False)
    fcntl.flock(lock, fcntl.LOCK_UN)
    lock.close()
    return table


def load(root: Path) -> pd.DataFrame:
    p = companies_path(root)
    return pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=COLUMNS)
