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

from .exchanges import UA, download_resume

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
    from .sec import user_agent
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
            download_resume(url, new, h, attempts=6, log=log)
            new.replace(path)
            n += 1
            log(f"  {c}: refreshed ({size / 1e6:.1f} MB)")
        except Exception as e:  # noqa: BLE001
            log(f"  {c}: {type(e).__name__} {str(e)[:120]}")
        time.sleep(PAUSE)
    log(f"BIS refresh: {n} of {len(BIS_REFRESH)} files newer at the BIS")
    return n


def imf(root: Path, log=print) -> int:
    from .sources.official import download_imf
    from .universe import IMF_ALL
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
    from .sec import user_agent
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
    from .sec import user_agent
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


def esef(root: Path, countries=("FR", "NL", "IT", "SE", "GB", "DE", "IE", "CH", "AT", "BE", "ES", "FI", "DK", "NO", "PT"),
         log=print) -> int:
    """filings.xbrl.org: the filing index (all pages), then the xBRL-JSON of every filing from our markets."""
    d = raw(root, "esef")
    meta, url, pages = [], "https://filings.xbrl.org/api/filings?page%5Bsize%5D=200", 0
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
        if j is None:
            break
        for item in j.get("data", []):
            a = item.get("attributes", {})
            meta.append({"id": item.get("id"), **{k: a.get(k) for k in ("country", "period_end", "date_added", "fxo_id",
                                                                       "json_url", "package_url", "report_url",
                                                                       "error_count", "warning_count")}})
        url = (j.get("links") or {}).get("next")
        pages += 1
        time.sleep(0.5)
    import pandas as pd
    idx = pd.DataFrame(meta)
    old = d / "index.parquet"
    prev = pd.read_parquet(old) if old.exists() else pd.DataFrame()
    if url is not None or len(idx) < 0.9 * len(prev):  # the index fetch stopped early: keep the saved one
        log(f"ESEF index fetch incomplete ({len(idx):,} vs {len(prev):,} saved); using the saved index")
        idx = prev
    else:
        idx.to_parquet(old, index=False)
    log(f"ESEF index: {len(idx):,} filings, by country {idx['country'].value_counts().head(20).to_dict() if len(idx) else {}}")
    todo = idx[idx["country"].isin(countries) & idx["json_url"].notna()] if len(idx) else idx
    ok = 0
    for r in todo.itertuples():
        path = d / "json" / str(r.country) / f"{r.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        existed = path.exists()
        ok += _get(requests.compat.urljoin("https://filings.xbrl.org/", r.json_url), path,
                   {"User-Agent": "country-data-research-pipeline/0.1"}, log, quiet_missing=True)
        if not existed:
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


def portwatch(root: Path, log=print) -> int:
    """IMF PortWatch (ArcGIS REST, keyless): daily chokepoint transits, and daily port calls, imports and exports
    summed by country on the server (Daily_Ports_Data grouped by ISO3 and date), so no port-level download."""
    import json as _json
    base = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/{}/FeatureServer/0/query"
    d, total = raw(root, "portwatch"), 0

    def get_json(url: str, params: dict, timeout: int = 180) -> dict:  # the connection drops often: retry
        for attempt in range(1, 7):
            try:
                return requests.get(url, params=params, headers=UA, timeout=timeout).json()
            except (requests.RequestException, ValueError):
                if attempt == 6:
                    raise
                time.sleep(20 * attempt)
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
    from .catalogue import load_series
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
                break
            feats = j.get("features") or []
            out += [f.get("attributes", {}) for f in feats]
            if len(feats) < 1000:
                break
            offset += len(feats)
            time.sleep(0.3)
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
             "imf": imf, "bis_refresh": bis_refresh})
