"""Raw downloads for the extension layers, kept as the publisher's files under data/raw/<source>/.

  python -m country_data bulk <job> [<job> ...]

Jobs (all keyless; each file is fetched once and skipped when present, so a rerun only adds what is new):
  sec_insider   SEC Forms 3/4/5 data sets, quarterly ZIPs from 2006 Q1
  bis_fin       BIS bulk files: credit (WS_TC), credit-to-GDP gaps, debt service ratios, property prices, EERs
  cboe_vol      Cboe volatility index histories (VIX from 1990 and siblings)
  finra_short   FINRA consolidated daily short-sale volume (CNMS) from 2018-08-01
  sfc_short     Hong Kong SFC weekly aggregated reportable short positions (CSV)
  benchmarks    Ken French momentum factors (US, developed, emerging) for checking our own characteristics
  uncertainty   World Uncertainty Index, Trade Policy Uncertainty and Geopolitical Risk files
  bis_refresh   re-download the BIS bulk files when the BIS has published a newer copy (HEAD: Last-Modified / size),
                including the large banking files the dyads read (CBS, LBS, debt securities; quarterly)
  euklems       EU KLEMS & INTANProd growth accounts, 2025 release (Luiss Lab): one 205 MB CSV for 30 countries, cut to
                the total economy and the market economy -> data/raw/euklems/aggregates.parquet
  imf           IMF SDMX all-country downloads for universe.IMF_ALL (CPI, PPI, production, reserves, trade, money,
                labour, quarterly GDP, interest rates); refreshed on every run (about 40 requests)
Requests are sequential and paced; a 403/404 is logged and skipped, never retried with other headers.
"""
from __future__ import annotations

import re
import os
import time
from datetime import date, timedelta
from pathlib import Path

import requests

from country_data.equity.exchanges import UA, download_resume, on_hotspot

PAUSE = 0.4
BIS_FIN = ["WS_TC", "WS_CREDIT_GAP", "WS_DSR", "WS_SPP", "WS_EER"]
CBOE = ["VIX", "VVIX", "VIX9D", "VIX3M", "VXEEM", "OVX", "GVZ"]
FRENCH = ["F-F_Momentum_Factor_CSV.zip", "Developed_Mom_Factor_CSV.zip", "Emerging_MOM_Factor_CSV.zip",
          "F-F_Research_Data_Factors_CSV.zip"]
UNCERTAINTY_PAGES = {"wui": "https://worlduncertaintyindex.com/data/",
                     "gpr": "https://www.matteoiacoviello.com/gpr.htm",
                     "tpu": "https://www.matteoiacoviello.com/tpu.htm"}


def raw(root: Path, source: str) -> Path:
    d = Path(root) / "raw" / source
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get(url: str, path: Path, headers: dict, log, quiet_missing: bool = False) -> bool:
    """One small file. True if stored (or already there)."""
    if path.exists() and path.stat().st_size > 0:
        return True
    try:
        r = requests.get(url, headers=headers, timeout=120)
    except requests.RequestException as e:
        log(f"  {path.name}: {type(e).__name__}")
        return False
    if r.status_code != 200 or not r.content:
        if not quiet_missing:
            log(f"  {path.name}: HTTP {r.status_code}")
        return False
    path.write_bytes(r.content)
    return True


def sec_insider(root: Path, log=print) -> int:
    from country_data.filings.sec import user_agent
    h = {"User-Agent": user_agent()}
    d, n, today = raw(root, "sec_insider"), 0, date.today()
    for year in range(2006, today.year + 1):
        for q in range(1, 5):
            if date(year, 3 * q, 1) > today:
                break
            name = f"{year}q{q}_form345.zip"
            if (d / name).exists():
                n += 1
                continue
            for base in ("structureddata", "datastandardsinnovation"):
                url = f"https://www.sec.gov/files/{base}/data/insider-transactions-data-sets/{name}"
                try:
                    if requests.head(url, headers=h, timeout=60).status_code == 200:
                        download_resume(url, d / name, h, log=log)
                        n += 1
                        break
                except requests.RequestException:
                    pass
                time.sleep(PAUSE)
            else:
                log(f"  {name}: not found under either SEC path")
    log(f"SEC insider: {n} quarterly files")
    return n


def bis_fin(root: Path, log=print) -> int:
    d = raw(root, "bis")
    ok = sum(_get(f"https://data.bis.org/static/bulk/{c}_csv_flat.zip", d / f"{c}_csv_flat.zip",
                  {"User-Agent": "country-data-research-pipeline/0.1"}, log) for c in BIS_FIN)
    log(f"BIS: {ok}/{len(BIS_FIN)} bulk files")
    return ok


def cboe_vol(root: Path, log=print) -> int:
    d = raw(root, "cboe")
    ok = 0
    for c in CBOE:
        path = d / f"{c}_History.csv"
        path.unlink(missing_ok=True)  # small, refreshed daily
        ok += _get(f"https://cdn-api.cboe.com/api/global/us_indices/daily_prices/{c}_History.csv", path, UA, log)
        time.sleep(PAUSE)
    log(f"Cboe: {ok}/{len(CBOE)} files")
    return ok


def finra_short(root: Path, start: date = date(2018, 8, 1), log=print) -> int:
    d, n, day = raw(root, "finra_short"), 0, start
    while day < date.today():
        if day.weekday() < 5:
            path = d / f"CNMSshvol{day:%Y%m%d}.txt"
            existed = path.exists()
            if _get(f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{day:%Y%m%d}.txt", path, UA, log,
                    quiet_missing=True):
                n += 1
                if not existed:
                    time.sleep(PAUSE)
        day += timedelta(days=1)
    log(f"FINRA: {n} daily files")
    return n


def sfc_short(root: Path, start: date = date(2012, 1, 6), log=print) -> int:
    d, n, day = raw(root, "sfc_short"), 0, start
    while day.weekday() != 4:
        day += timedelta(days=1)
    while day < date.today():
        got = False
        for cand in (day, day - timedelta(days=1)):  # Friday, or Thursday before a Friday holiday
            for sep in ("_", "__"):
                name = f"Short_Position_Reporting_Aggregated_Data{sep}{cand:%Y%m%d}.csv"
                url = f"https://www.sfc.hk/-/media/EN/pdf/spr/{cand:%Y/%m/%d}/{name}"
                path = d / f"{cand:%Y%m%d}.csv"
                existed = path.exists()
                if _get(url, path, UA, log, quiet_missing=True):
                    got = True
                    if not existed:
                        time.sleep(PAUSE)
                    break
            if got:
                break
        n += got
        day += timedelta(days=7)
    log(f"SFC: {n} weekly files")
    return n


def benchmarks(root: Path, log=print) -> int:
    d = raw(root, "french")
    ok = sum(_get(f"https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{f}", d / f, UA, log) for f in FRENCH)
    log(f"French: {ok}/{len(FRENCH)} files")
    return ok


def uncertainty(root: Path, log=print) -> int:
    """The authors' pages link their current files; take every .xls/.xlsx/.csv linked from each page."""
    d, ok = raw(root, "uncertainty"), 0
    for key, page in UNCERTAINTY_PAGES.items():
        try:
            html = requests.get(page, headers=UA, timeout=120).text
        except requests.RequestException as e:
            log(f"  {key}: page failed ({type(e).__name__})")
            continue
        links = sorted(set(re.findall(r'href="([^"]+\.(?:xlsx?|csv))"', html, flags=re.I)))
        for link in links:
            url = requests.compat.urljoin(page, link)
            ok += _get(url, d / f"{key}__{Path(link).name}", UA, log)
            time.sleep(PAUSE)
        log(f"  {key}: {len(links)} data files linked")
    log(f"Uncertainty: {ok} files")
    return ok


JOBS = {"sec_insider": sec_insider, "bis_fin": bis_fin, "cboe_vol": cboe_vol, "finra_short": finra_short,
        "sfc_short": sfc_short, "benchmarks": benchmarks, "uncertainty": uncertainty}


BIS_REFRESH = ["WS_CBPOL", "WS_CBTA", "WS_CPP", "WS_CREDIT_GAP", "WS_DPP", "WS_DSR", "WS_EER", "WS_GLI",
               "WS_LONG_CPI", "WS_SPP", "WS_TC", "WS_XRU",
               "WS_CBS_PUB", "WS_LBS_D_PUB", "WS_DEBT_SEC2_PUB"]  # large (90-370 MB), quarterly: usually skipped


def bis_refresh(root: Path, log=print) -> int:
    from email.utils import parsedate_to_datetime
    d, h, n = raw(root, "bis"), {"User-Agent": "country-data-research-pipeline/0.1"}, 0
    for c in BIS_REFRESH:
        url, path = f"https://data.bis.org/static/bulk/{c}_csv_flat.zip", d / f"{c}_csv_flat.zip"
        try:
            r = requests.head(url, headers=h, timeout=60)
            r.raise_for_status()
            size = int(r.headers.get("content-length", 0))
            modified = parsedate_to_datetime(r.headers["last-modified"]).timestamp() if "last-modified" in r.headers else 0
            if path.exists() and path.stat().st_size == size and path.stat().st_mtime >= modified:
                continue
            new = path.with_suffix(".new")
            new.unlink(missing_ok=True)
            part = new.with_suffix(".new.part")
            if part.exists() and (part.stat().st_mtime < modified or not modified):
                part.unlink()  # left by a run that gave up before the BIS published this copy: do not resume into it
            download_resume(url, new, h, attempts=6, log=log)
            if size and new.stat().st_size != size:
                new.unlink()
                raise RuntimeError(f"size {new.name} differs from the BIS's {size:,} bytes; not used")
            new.replace(path)
            n += 1
            log(f"  {c}: refreshed ({size / 1e6:.1f} MB)")
        except Exception as e:  # noqa: BLE001
            log(f"  {c}: {type(e).__name__} {str(e)[:120]}")
        time.sleep(PAUSE)
    log(f"BIS refresh: {n} of {len(BIS_REFRESH)} files newer at the BIS")
    return n


def imf(root: Path, log=print) -> int:
    from country_data.sources.official import download_imf
    from country_data.core.universe import IMF_ALL
    ok, todo = 0, sorted({(v[0], v[1]) for v in IMF_ALL.values()})
    for flow, pattern in todo:
        for attempt in range(3):
            try:
                p = download_imf(flow, pattern)
                ok += 1
                log(f"  {flow} {pattern}: {p.stat().st_size / 1e6:.1f} MB")
                break
            except Exception as e:  # noqa: BLE001
                log(f"  {flow} {pattern}: {type(e).__name__} {str(e)[:120]} (attempt {attempt + 1})")
                time.sleep(20 * (attempt + 1))
        time.sleep(1.0)
    log(f"IMF: {ok}/{len(todo)} downloads")
    return ok


def run(root: Path, jobs: list[str], log=print) -> dict:
    out = {}
    for j in jobs:
        log(f"== {j}")
        out[j] = JOBS[j](root, log=log)
    return out


# ---------------------------------------------------------------- more raw sources (each on its own host)

def _links(page: str, pattern: str, log) -> list[str]:
    try:
        html = requests.get(page, headers=UA, timeout=120).text
    except requests.RequestException as e:
        log(f"  {page}: {type(e).__name__}")
        return []
    return sorted({requests.compat.urljoin(page, h) for h in re.findall(r'href="([^"]+)"', html) if re.search(pattern, h, re.I)})


def _fetch_links(root: Path, source: str, page: str, pattern: str, log, limit: int = 50) -> int:
    d, ok = raw(root, source), 0
    links = _links(page, pattern, log)
    for url in links[:limit]:
        ok += _get(url, d / Path(url.split("?")[0]).name, UA, log)
        time.sleep(PAUSE)
    log(f"{source}: {ok}/{len(links)} files from {page}")
    return ok


def sec_fsds(root: Path, log=print) -> int:
    """SEC Financial Statement Data Sets: every face-statement number as filed, quarterly from 2009 Q1."""
    from country_data.filings.sec import user_agent
    h, d, n, today = {"User-Agent": user_agent()}, raw(root, "sec_fsds"), 0, date.today()
    for year in range(2009, today.year + 1):
        for q in range(1, 5):
            if date(year, 3 * q, 1) > today:
                break
            name = f"{year}q{q}.zip"
            if (d / name).exists():
                n += 1
                continue
            for base in ("files/dera/data/financial-statement-data-sets", "files/structureddata/data/financial-statement-data-sets",
                         "files/datastandardsinnovation/data/financial-statement-data-sets"):
                url = f"https://www.sec.gov/{base}/{name}"
                try:
                    if requests.head(url, headers=h, timeout=60).status_code == 200:
                        download_resume(url, d / name, h, log=log)
                        n += 1
                        break
                except requests.RequestException:
                    pass
                time.sleep(1.0)
            else:
                log(f"  {name}: not found")
    log(f"SEC FSDS: {n} quarterly files")
    return n


def sec_13f(root: Path, log=print) -> int:
    """SEC Form 13F data sets (institutional holdings), quarterly from 2013 Q2 (three-month windows from 2024)."""
    from country_data.filings.sec import user_agent
    h = {"User-Agent": user_agent()}
    d = raw(root, "sec_13f")
    page = "https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets"
    try:
        html = requests.get(page, headers=h, timeout=120).text
    except requests.RequestException as e:
        log(f"13F page: {type(e).__name__}")
        return 0
    links = sorted({requests.compat.urljoin(page, x) for x in re.findall(r'href="([^"]+form13f\.zip)"', html)})
    n = 0
    for url in links:
        path = d / url.rsplit("/", 1)[-1]
        if not path.exists():
            try:
                download_resume(url, path, h, log=log)
            except Exception as e:  # noqa: BLE001
                log(f"  {path.name}: {e}")
                continue
            time.sleep(1.0)
        n += 1
    log(f"SEC 13F: {n}/{len(links)} files")
    return n


def _esef_index(d: Path, log) -> "pd.DataFrame":
    """The index of filings.xbrl.org: the stored one plus the filings added since. Pages come newest first, and reading
    stops a week before the newest stored filing (the whole index is about 28,000 filings on 140 slow pages)."""
    import pandas as pd
    path = d / "index.parquet"
    prev = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=["id", "date_added"])
    known = str(pd.Timestamp(prev["date_added"].max()) - pd.Timedelta(days=7)) if len(prev) else ""
    meta, count, pages = [], 0, 0
    url = "https://filings.xbrl.org/api/filings?sort=-date_added&page%5Bsize%5D=200"
    while url:
        j = None
        for attempt in range(4):  # the API sometimes answers a page with a non-JSON error: wait and retry
            try:
                r = requests.get(url, headers={"User-Agent": "country-data-research-pipeline/0.1"}, timeout=120)
                if r.status_code == 429:  # rate limited: wait as long as the server asks (default 15 minutes)
                    wait = int(r.headers.get("Retry-After", "900") or 900)
                    log(f"  index page {pages}: 429 Too Many Requests, waiting {wait}s")
                    time.sleep(min(wait, 3600))
                    continue
                j = r.json()
                break
            except Exception as e:  # noqa: BLE001
                log(f"  index page {pages}: {type(e).__name__} (attempt {attempt + 1})")
                time.sleep(30 * (attempt + 1))
        if not j or not j.get("data"):  # stopped early: half an index would hide the filings in between
            log(f"ESEF index fetch incomplete; using the saved index ({len(prev):,} filings)")
            return prev
        for item in j["data"]:
            a = item.get("attributes", {})
            meta.append({"id": item.get("id"), **{k: a.get(k) for k in ("country", "period_end", "date_added", "fxo_id",
                                                                       "json_url", "package_url", "report_url",
                                                                       "error_count", "warning_count")}})
        count, pages = (j.get("meta") or {}).get("count", 0), pages + 1
        url = (j.get("links") or {}).get("next") if str(meta[-1]["date_added"]) >= known else None
        time.sleep(0.5)
    new = pd.DataFrame(meta)
    idx = pd.concat([new, prev[~prev["id"].isin(new["id"])]], ignore_index=True)
    tmp = path.with_suffix(".tmp")
    idx.to_parquet(tmp, index=False)
    tmp.replace(path)
    log(f"ESEF index: {len(idx):,} filings ({len(idx) - len(prev):,} new; the site counts {count:,}), "
        f"by country {idx['country'].value_counts().head(20).to_dict()}")
    return idx


def esef(root: Path, countries=None, log=print) -> int:
    """filings.xbrl.org: the filing index, then the xBRL-JSON of every filing not yet stored from the countries in
    esef.ISO2_TO_3 (every country in the index but Ukraine), in that order."""
    from country_data.filings.esef import ISO2_TO_3
    countries = tuple(countries or ISO2_TO_3)
    d = raw(root, "esef")
    idx = _esef_index(d, log)
    todo = idx[idx["country"].isin(countries) & idx["json_url"].notna()] if len(idx) else idx
    if len(todo):
        todo = todo.assign(_o=todo["country"].map({c: i for i, c in enumerate(countries)})).sort_values("_o", kind="stable")
    ok, h = 0, {"User-Agent": "country-data-research-pipeline/0.1"}
    for r in todo.itertuples():
        path = d / "json" / str(r.country) / f"{r.id}.json"
        if path.exists() and path.stat().st_size > 0:
            ok += 1
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        url = requests.compat.urljoin("https://filings.xbrl.org/", r.json_url)
        for attempt in range(2):
            try:
                resp = requests.get(url, headers=h, timeout=120)
            except requests.RequestException as e:
                log(f"  {path.name}: {type(e).__name__}")
                break
            if resp.status_code == 429 and attempt == 0:  # rate limited: wait as long as the server asks, retry once
                ra = resp.headers.get("Retry-After", "")
                wait = int(ra) if ra.isdigit() else 900
                log(f"  {path.name}: 429 Too Many Requests, waiting {wait}s")
                time.sleep(min(wait, 3600))
                continue
            if resp.status_code in (403, 429):  # refused, or still limited after waiting: stop, never work around it
                log(f"  {path.name}: HTTP {resp.status_code}; stopping the ESEF download")
                log(f"ESEF: {ok:,}/{len(todo):,} xBRL-JSON files (stopped)")
                return ok
            if resp.status_code == 200 and resp.content.lstrip()[:1] == b"{":
                tmp = path.with_suffix(".json.part")  # write whole or not at all: a stored file is never fetched again
                tmp.write_bytes(resp.content)
                tmp.replace(path)
                ok += 1
            elif resp.status_code != 404:
                log(f"  {path.name}: " + ("not JSON" if resp.status_code == 200 else f"HTTP {resp.status_code}"))
            break
        time.sleep(2.0)  # filings.xbrl.org rate-limits (429 seen 2026-12-03)
    log(f"ESEF: {ok:,}/{len(todo):,} xBRL-JSON files")
    return ok


def gleif(root: Path, log=print) -> int:
    """GLEIF golden copy (all LEIs) and the ISIN-to-LEI mapping file."""
    d, ok = raw(root, "gleif"), 0
    try:
        j = requests.get("https://goldencopy.gleif.org/api/v2/golden-copies/publishes/latest", headers=UA, timeout=120).json()
        url = j["data"]["lei2"]["full_file"]["csv"]["url"]
        download_resume(url, d / "lei2_golden_copy.csv.zip", UA, log=log)
        ok += 1
    except Exception as e:  # noqa: BLE001
        log(f"  golden copy: {type(e).__name__}: {str(e)[:120]}")
    ok += _fetch_links(root, "gleif", "https://www.gleif.org/en/lei-data/lei-mapping/download-isin-to-lei-relationship-files",
                       r"isin.*\.(zip|csv)", log, limit=2)
    return ok


def twse_margin(root: Path, start: date = date(2001, 1, 2), log=print) -> int:
    """TWSE daily margin trading and short balances per stock (MI_MARGN), one file a day from 2001."""
    d, n, day = raw(root, "twse_margin"), 0, start
    while day < date.today():
        if day.weekday() < 5:
            path = d / f"{day:%Y%m%d}.json"
            if not path.exists():
                url = f"https://www.twse.com.tw/exchangeReport/MI_MARGN?response=json&date={day:%Y%m%d}&selectType=ALL"
                try:
                    r = requests.get(url, headers=UA, timeout=90)
                    if r.status_code == 200 and r.text.lstrip().startswith("{"):
                        path.write_text(r.text)
                        n += 1
                    elif r.status_code != 200:
                        log(f"  {day}: HTTP {r.status_code}; pausing 5 min")
                        time.sleep(300)
                except requests.RequestException as e:
                    log(f"  {day}: {type(e).__name__}")
                    time.sleep(60)
                time.sleep(2.0)
            else:
                n += 1
        day += timedelta(days=1)
    log(f"TWSE margin: {n} days")
    return n


HKEX = "https://www1.hkexnews.hk"
HKEX_KINDS = {"final": "13300", "interim": "13400"}  # HKEXnews tier-2 codes: Final Results, Interim Results


def _hkex_month(d: Path, kind: str, m, log) -> list[dict]:
    """One month of an HKEXnews results category (metadata only), cached; the last two months are asked again."""
    import json
    import pandas as pd
    cache = d / "index" / f"{kind}-{m}.json"
    if cache.exists() and m < pd.Period(date.today(), "M") - 1:
        return json.loads(cache.read_text())
    url = (f"{HKEX}/search/titleSearchServlet.do?sortDir=0&sortByOptions=DateTime&category=0&market=SEHK&stockId=-1"
           f"&documentType=-1&fromDate={m.start_time:%Y%m%d}&toDate={m.end_time:%Y%m%d}&title=&searchType=1"
           f"&t1code=10000&t2Gcode=3&t2code={HKEX_KINDS[kind]}&rowRange=5000&lang=E")
    for attempt in range(3):  # timeouts, SSL and connection errors: wait and ask again
        try:
            r = requests.get(url, headers=UA, timeout=120)
            break
        except requests.RequestException as e:
            log(f"  HKEX index {kind} {m}: {type(e).__name__} (attempt {attempt + 1})")
            if attempt == 2:
                raise
            time.sleep(60)
    r.raise_for_status()  # any HTTP error, or a reply that is not JSON, stops the job (caller)
    j = r.json()
    rows = json.loads(j["result"]) if isinstance(j.get("result"), str) else (j.get("result") or [])
    if j.get("hasNextRow"):
        log(f"  HKEX {kind} {m}: more than 5,000 rows; only the first 5,000 kept")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(rows))
    time.sleep(2.0)
    return rows


def hkex(root: Path, first: int = 2007, floor_gb: float = 25.0, log=print) -> int:
    """Hong Kong: HKEXnews results announcements (final results, then interim results) of the companies in the
    HKG price universe: the 500 largest companies first (96% of the market's value), newest first. Announcements carry
    the primary statements at about a seventh of an annual report's size. These are PDF documents, not numbers:
    extracting figures is a separate step. Stops on a 403, a second 429 or a reply that is not a PDF, on a phone's
    hotspot, and when free disk falls to `floor_gb`."""
    import shutil
    import pandas as pd
    from country_data.equity.prices import equity_dir
    d = raw(root, "hkex")
    u = pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol", "iso3", "market_cap"])
    u = u[u["iso3"] == "HKG"].sort_values("market_cap", ascending=False, na_position="last")
    codes = {f"{int(s.split('.')[0]):05d}": n for n, s in enumerate(u["symbol"]) if s.split(".")[0].isdigit()}  # size rank
    months = pd.period_range(f"{first}-01", pd.Timestamp(date.today()).strftime("%Y-%m"), freq="M")[::-1]
    rows = []
    for kind in HKEX_KINDS:
        for m in months:
            try:
                rows += [{**r, "kind": kind} for r in _hkex_month(d, kind, m, log)]
            except (requests.RequestException, ValueError, KeyError) as e:
                log(f"  HKEX index {kind} {m}: {type(e).__name__}; stopping (rerun to resume)")
                return 0
    idx = pd.DataFrame(rows)
    idx["code"] = idx["STOCK_CODE"].astype(str).str.split("<br/>").str[0].str.strip()
    idx = idx[idx["code"].isin(codes) & (idx["FILE_TYPE"] == "PDF") & idx["FILE_LINK"].notna()]
    idx["when"] = pd.to_datetime(idx["DATE_TIME"], format="%d/%m/%Y %H:%M", errors="coerce")
    idx = idx.drop_duplicates("FILE_LINK").assign(small=idx["code"].map(codes) // 500)  # by groups of 500 companies
    idx = idx.sort_values(["small", "when"], ascending=[True, False])
    idx.drop(columns=["when", "small"]).to_parquet(d / "index.parquet", index=False)
    log(f"HKEX index: {len(idx):,} results announcements for {idx['code'].nunique():,} of {len(codes):,} universe "
        f"companies ({idx['kind'].value_counts().to_dict()})")
    ok = got = 0
    for r in idx.itertuples():
        path = d / r.kind / r.FILE_LINK.split("/")[-3] / r.FILE_LINK.split("/")[-1]
        if path.exists():
            ok += 1
            continue
        if shutil.disk_usage(d).free < floor_gb * 1e9:
            log(f"HKEX: free disk below {floor_gb:.0f} GB; stopping ({ok:,}/{len(idx):,} stored)")
            return ok
        if on_hotspot():
            log(f"HKEX: on a phone's hotspot; stopping ({ok:,} stored so far; rerun on Wi-Fi to go on)")
            return ok
        for attempt in range(2):
            try:
                resp = requests.get(HKEX + r.FILE_LINK, headers=UA, timeout=(30, 300))
            except requests.RequestException as e:
                log(f"  {path.name}: {type(e).__name__}")
                break
            if resp.status_code == 429 and attempt == 0:
                ra = resp.headers.get("Retry-After", "")
                wait = int(ra) if ra.isdigit() else 900
                log(f"  {path.name}: 429 Too Many Requests, waiting {wait}s")
                time.sleep(min(wait, 3600))
                continue
            if resp.status_code in (403, 429) or (resp.status_code == 200 and not resp.content.startswith(b"%PDF")):
                log(f"  {path.name}: HTTP {resp.status_code} {resp.content[:200]!r}; stopping the HKEX download")
                log(f"HKEX: {ok:,}/{len(idx):,} stored (stopped)")
                return ok
            if resp.status_code == 200:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".pdf.part")
                tmp.write_bytes(resp.content)
                tmp.replace(path)
                ok, got = ok + 1, got + 1
                if got % 200 == 0:
                    log(f"  HKEX: {ok:,}/{len(idx):,} stored; last {r.kind} {r.DATE_TIME}")
            elif resp.status_code != 404:
                log(f"  {path.name}: HTTP {resp.status_code}")
            break
        time.sleep(2.0)
    log(f"HKEX: {ok:,}/{len(idx):,} results announcements stored")
    return ok


def twse_xbrl(root: Path, first: int = 2013, log=print) -> int:
    """Taiwan: MOPS bulk financial reports, one zip a quarter holding every listed and OTC company's report as inline
    XBRL (.html), newest published quarter first, back to 2013Q1 (IFRS adoption). The server answers a range request
    with the whole file and sends no size, so each zip is streamed to .part and kept only if it opens as a zip. Any
    other reply stops the job (a security page or an unpublished quarter): read it before going further."""
    import zipfile
    d, today = raw(root, "twse_xbrl"), date.today()
    due = {1: (5, 15), 2: (8, 14), 3: (11, 14), 4: (3, 31)}  # filing deadlines; Q4 is due the next year
    quarters = [(y, q) for y in range(today.year, first - 1, -1) for q in (4, 3, 2, 1)
                if date(y + (q == 4), *due[q]) + timedelta(days=7) <= today]
    n = 0
    for y, q in quarters:
        name = f"tifrs-{y}Q{q}.zip"
        path, part = d / name, d / f"{name}.part"
        if path.exists():
            n += 1
            continue
        url = f"https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&fileName={name}&filePath=/home/html/nas/ifrs/{y}/"
        for attempt in range(3):  # a dropped connection or a zip cut short (no size is sent) is fetched again
            t0, size, head, status = time.time(), 0, b"", None
            try:
                with requests.get(url, headers=UA, timeout=(30, 300), stream=True) as r, open(part, "wb") as f:
                    status = r.status_code
                    for chunk in r.iter_content(1 << 20):
                        head = head or chunk[:300]
                        f.write(chunk)
                        size += len(chunk)
            except requests.RequestException as e:
                log(f"  {name}: {type(e).__name__} after {size / 1e6:.0f} MB (attempt {attempt + 1})")
                time.sleep(60)
                continue
            if status != 200 or head[:4] != b"PK\x03\x04":
                part.unlink(missing_ok=True)
                log(f"  {name}: HTTP {status}, not a zip; stopping. First bytes: {head[:300]!r}")
                log(f"TWSE XBRL: {n}/{len(quarters)} quarterly zips (stopped)")
                return n
            try:
                with zipfile.ZipFile(part) as z:
                    members = len(z.namelist())
            except zipfile.BadZipFile:
                members = 0
            if members:
                break
            log(f"  {name}: {size / 1e6:.0f} MB but it does not open as a zip (cut short?) (attempt {attempt + 1})")
            time.sleep(60)
        else:
            part.unlink(missing_ok=True)
            log(f"TWSE XBRL: {name} failed 3 times; stopping ({n}/{len(quarters)} quarterly zips)")
            return n
        part.replace(path)
        n += 1
        log(f"  {name}: {size / 1e6:.0f} MB, {members:,} files, {time.time() - t0:.0f}s")
        time.sleep(15)
    log(f"TWSE XBRL: {n}/{len(quarters)} quarterly zips")
    return n


def portwatch(root: Path, log=print) -> int:
    """IMF PortWatch (ArcGIS REST, keyless): daily chokepoint transits, and daily port calls, imports and exports
    summed by country on the server (Daily_Ports_Data grouped by ISO3 and date), so no port-level download."""
    import json as _json
    base = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/{}/FeatureServer/0/query"
    d, total = raw(root, "portwatch"), 0

    def get_json(url: str, params: dict, timeout: int = 180) -> dict:  # the connection drops often: retry
        for attempt in range(1, 7):
            try:
                j = requests.get(url, params=params, headers=UA, timeout=timeout).json()
                if "error" in j:  # a refusal arrives as HTTP 200: 429, the service's shared quota per minute
                    raise ValueError(str(j["error"])[:200])
                return j
            except (requests.RequestException, ValueError):
                if attempt == 6:
                    raise
                time.sleep(60 + 13 * attempt)  # the 60 s it asks for, then another part of the (shared) minute
        return {}

    rows, offset = [], 0
    only_missing = bool(os.environ.get("PORTWATCH_MISSING_ONLY")) and (d / "Daily_Chokepoints_Data.json").exists()
    while not only_missing:
        params = {"where": "1=1", "outFields": "*", "f": "json", "resultOffset": offset, "resultRecordCount": 1000,
                  "orderByFields": "ObjectId"}
        j = get_json(base.format("Daily_Chokepoints_Data"), params, 120)
        feats = j.get("features") or []
        rows += [f.get("attributes", {}) for f in feats]
        if len(feats) < 1000:
            break
        offset += len(feats)
        time.sleep(0.3)
    if not only_missing:
        (d / "Daily_Chokepoints_Data.json").write_text(_json.dumps(rows))
        log(f"PortWatch chokepoints: {len(rows):,} rows")
        total += len(rows)
    # country-level daily trade (PortWatch's own country aggregates; server-side statistics are refused)
    keep = "ISO3,country,date,portcalls,portcalls_container,portcalls_tanker,portcalls_dry_bulk,import,export"
    from country_data.core.catalogue import load_series
    have = {p.stem.removeprefix("trade_country_") for p in d.glob("trade_country_*.json")}
    wanted = ["WLD"] + sorted({x.source_code.split(":")[1] for x in load_series() if x.source == "portwatch"
                               and x.source_code.startswith("trade:")})
    for iso3 in [c for c in wanted if c not in have or not os.environ.get("PORTWATCH_MISSING_ONLY")]:
        out, offset = [], 0
        while True:
            params = {"where": f"ISO3='{iso3}'", "outFields": keep, "orderByFields": "date", "resultOffset": offset,
                      "resultRecordCount": 1000, "f": "json"}
            try:
                j = get_json(base.format("Daily_Trade_Data_REG"), params)
            except Exception as e:  # noqa: BLE001
                log(f"  {iso3} @ {offset}: {type(e).__name__}")
                out = []
                break
            feats = j.get("features") or []
            out += [f.get("attributes", {}) for f in feats]
            if len(feats) < 1000:
                break
            offset += len(feats)
            time.sleep(0.3)
        if not out:  # nothing, or cut short: keep the stored file (28 Dec 2026: refusals blanked all of them)
            log(f"  {iso3}: no answer, stored file kept")
            continue
        (d / f"trade_country_{iso3}.json").write_text(_json.dumps(out))
        total += len(out)
        log(f"  {iso3}: {len(out):,} days")
        time.sleep(0.3)
    log(f"PortWatch: {total:,} rows")
    return total


COUNTRY_ARTICLES = {"USA": "United_States", "GBR": "United_Kingdom", "FRA": "France", "DEU": "Germany",
                    "CHE": "Switzerland", "NLD": "Netherlands", "ITA": "Italy", "IRL": "Republic_of_Ireland",
                    "JPN": "Japan", "HKG": "Hong_Kong", "CHN": "China", "TWN": "Taiwan", "AUS": "Australia",
                    "KOR": "South_Korea", "CAN": "Canada", "BRA": "Brazil", "MEX": "Mexico", "IDN": "Indonesia",
                    "SGP": "Singapore", "SWE": "Sweden", "ISR": "Israel", "ZAF": "South_Africa",
                    "SAU": "Saudi_Arabia", "ARE": "United_Arab_Emirates", "VNM": "Vietnam", "IND": "India",
                    "EMU": "Eurozone"}


def bis_more(root: Path, log=print) -> int:
    """More BIS bulk files: long CPI series, global liquidity, debt securities, commercial property, central bank
    total assets, locational and consolidated banking statistics."""
    d, ok = raw(root, "bis"), 0
    for c in ("WS_LONG_CPI", "WS_GLI", "WS_DEBT_SEC2_PUB", "WS_CPP", "WS_CBTA", "WS_LBS_D_PUB", "WS_CBS_PUB", "WS_DPP"):
        path = d / f"{c}_csv_flat.zip"
        if path.exists():
            ok += 1
            continue
        try:
            download_resume(f"https://data.bis.org/static/bulk/{c}_csv_flat.zip", path,
                            {"User-Agent": "country-data-research-pipeline/0.1"}, attempts=6, log=log)
            ok += 1
        except Exception as e:  # noqa: BLE001
            log(f"  {c}: {e}")
    log(f"BIS more: {ok} files")
    return ok


def macro_history(root: Path, log=print) -> int:
    """Long-run macro databases: Jorda-Schularick-Taylor R6, Global Macro Database, JODI oil and gas."""
    d, ok = raw(root, "macro_history"), 0
    for url in ("https://www.macrohistory.net/app/download/9834512569/JSTdatasetR6.xlsx",):
        ok += _get(url, d / Path(url).name, UA, log)
    ok += _fetch_links(root, "macro_history", "https://www.globalmacrodata.com/data.html", r"\.(csv|xlsx|dta|zip)(\?|$)", log, limit=6)
    ok += _fetch_links(root, "macro_history", "https://jodidata.org/oil/database/data-downloads.aspx", r"\.(zip|csv)(\?|$)", log, limit=10)
    ok += _fetch_links(root, "macro_history", "https://www.jodidata.org/gas/database/data-downloads.aspx", r"\.(zip|csv)(\?|$)", log, limit=10)
    return ok


# The portal (euklems-intanprod-llee.luiss.it/download) links its files on Dropbox. Terms, read 2026-12-23: "Please cite
# this source whenever using this database" (Bontadini et al. 2023); no licence text found. A new release has a new link.
EUKLEMS_CSV = ("https://www.dropbox.com/scl/fi/vw1drt9u8i5vcqtrhqbxx/growth-accounts.csv"
               "?rlkey=1tfoq18uo9vtkadhx24p3tx59&dl=1")
EUKLEMS_INDUSTRIES = ["TOT", "MARKT"]  # total economy; market economy (without real estate and public services)


def euklems(root: Path, log=print) -> int:
    """EU KLEMS growth accounts: the whole CSV is kept as received; the fetcher reads the small extract."""
    import pandas as pd
    d = raw(root, "euklems")
    src, out = d / "growth-accounts-2025.csv", d / "aggregates.parquet"
    if not src.exists():
        download_resume(EUKLEMS_CSV, src, UA, attempts=6, log=log)
    if out.exists() and out.stat().st_mtime > src.stat().st_mtime:
        log("EU KLEMS: extract is newer than the file; skipped")
        return 0
    df = pd.read_csv(src, usecols=["nace_r2_code", "geo_code", "year", "var", "value"])
    df = df[df["nace_r2_code"].isin(EUKLEMS_INDUSTRIES)].dropna(subset=["value"])
    df = df.rename(columns={"nace_r2_code": "industry", "geo_code": "geo"}).reset_index(drop=True)
    if df.empty or df.duplicated(["industry", "geo", "year", "var"]).any():
        raise RuntimeError("EU KLEMS: empty extract or duplicate rows; the file's layout has changed")
    tmp = out.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(out)
    log(f"EU KLEMS: {df['geo'].nunique()} areas, {df['var'].nunique()} variables, {len(df):,} values")
    return 1


def factors_more(root: Path, log=print) -> int:
    """More Ken French factor files (developed and emerging 5 factors, international) and AQR data sets."""
    d = raw(root, "french")
    names = ["Developed_5_Factors_CSV.zip", "Emerging_5_Factors_CSV.zip", "Developed_ex_US_Mom_Factor_CSV.zip",
             "Europe_5_Factors_CSV.zip", "Japan_5_Factors_CSV.zip", "Asia_Pacific_ex_Japan_5_Factors_CSV.zip",
             "North_America_5_Factors_CSV.zip", "F-F_Research_Data_5_Factors_2x3_CSV.zip"]
    ok = sum(_get(f"https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{n}", d / n, UA, log) for n in names)
    ok += _fetch_links(root, "aqr", "https://www.aqr.com/Insights/Datasets", r"\.xlsx", log, limit=30)
    return ok


def conflict_sanctions(root: Path, log=print) -> int:
    """UCDP georeferenced conflict events (CSV) and the OFAC sanctions list."""
    ok = _fetch_links(root, "ucdp", "https://ucdp.uu.se/downloads/", r"ged\d+.*csv.*\.zip", log, limit=3)
    d = raw(root, "ofac")
    for n in ("sdn.csv", "add.csv", "alt.csv"):
        ok += _get(f"https://www.treasury.gov/ofac/downloads/{n}", d / n, UA, log)
    return ok


def cboe_more(root: Path, log=print) -> int:
    d, ok = raw(root, "cboe"), 0
    for c in ("VXN", "RVX", "VXD", "VXAPL", "VXAZN", "VXGOG", "VXGS", "VXIBM", "VXTLT", "SKEW"):
        ok += _get(f"https://cdn-api.cboe.com/api/global/us_indices/daily_prices/{c}_History.csv", d / f"{c}_History.csv", UA, log)
        time.sleep(PAUSE)
    log(f"Cboe more: {ok}")
    return ok


JOBS.update({"sec_fsds": sec_fsds, "sec_13f": sec_13f, "esef": esef, "gleif": gleif, "twse_margin": twse_margin,
             "portwatch": portwatch, "bis_more": bis_more, "macro_history": macro_history,
             "factors_more": factors_more, "conflict_sanctions": conflict_sanctions, "cboe_more": cboe_more,
             "imf": imf, "bis_refresh": bis_refresh, "euklems": euklems, "twse_xbrl": twse_xbrl, "hkex": hkex})
from country_data.bulk import macro_builds as _macrodb  # noqa: E402  (Track C builds: bis_flows, ...)
JOBS.update(_macrodb.JOBS)
