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
Requests are sequential and paced; a 403/404 is logged and skipped, never retried with other headers.
"""
from __future__ import annotations

import re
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


def run(root: Path, jobs: list[str], log=print) -> dict:
    out = {}
    for j in jobs:
        log(f"== {j}")
        out[j] = JOBS[j](root, log=log)
    return out
