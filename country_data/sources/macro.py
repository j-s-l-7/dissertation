"""Macro-investing sources (Track C of docs/DATASET_PLAN.md), all keyless, probed 2026-12-11.

source_code formats:
  fedgsw     "SVENY10"                Fed zero-coupon Treasury curve (Gurkaynak, Sack and Wright), daily from 1961
  fedtips    "TIPSY10", "BKEVEN10"    Fed TIPS real zero-coupon curve and breakeven inflation, daily from 1999
  fedh15     "RIFLGFCY10_N.B"         Fed H.15 Treasury constant maturities (Data Download Program), daily from 1962
  fedebp     "ebp", "gz_spread"       Fed excess bond premium and Gilchrist-Zakrajsek credit spread, monthly from 1973
  fedsloos   "SUBLPDCILS_N.Q"         Fed Senior Loan Officer Opinion Survey (net % tightening etc.), quarterly from 1990
  nyfed      "secured/sofr"           NY Fed reference rates: SOFR from 2018-04, EFFR ("unsecured/effr") from 2000-07
  boeiadb    "IUDSOIA"                Bank of England database series (SONIA from 1997), daily
  boecurve   "nominal:10"             BoE fitted spot curves, years to maturity: nominal (1979), real and inflation (1985)
  boj        "FM01:STRDCLUCON"        Bank of Japan time-series API, database:series (overnight call rate from 1985)
  chicagofed "NFCI"                   Chicago Fed financial conditions indices (NFCI, ANFCI, subindices), weekly from 1971
                                      (api.data.chicagofed.org; the old chicagofed.org file stopped in April 2026)
  oecdsdmx   "CLI:USA:LI"             OECD SDMX data, one all-area download a day per pull (PULLS), area, measure
  bisflows   "LBS.S.C.US"             BIS banking and debt-securities extract (country_data.bulk.macro_builds.bis_flows), quarterly
  cot        "legacy:099741:noncommercial"   CFTC report:contract code:trader group -> net long (long - short), weekly
                                      (tables written by `bulk cot`)
  breadth    "USA:up12m"              market breadth from company characteristics (`bulk breadth`), monthly
  bocq       "SLOS_BUS_LEND"          Bank of Canada Valet quarterly series, dated at quarter end
  shiller    "CAPE", "PE", "DY"       Shiller US stock market data (S&P composite), monthly from 1871 (shillerdata.com)
  ecbcs      "EA.ESI"                 European Commission business and consumer surveys, main indicators (seasonally
                                      adjusted), monthly from 1985: <area>.<ESI|EEI|CONS|INDU|SERV|RETA|BUIL>
  eurostat   "bop_eu6_q?geo=EA21&..." Eurostat dissemination API (JSON-stat), one series: every dimension but time fixed

Files are kept under data/raw/macro and re-downloaded when older than a day (archives: a week), so the parallel daily
run downloads each once; a failed download falls back to the stored copy.
"""
from __future__ import annotations

import io
import json
import os
import re
import time
import zipfile
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd
import requests

from country_data.sources.yahoo import NoData
from country_data.core import paths

HEADERS = {"User-Agent": "Mozilla/5.0 (country-data-research-pipeline/0.1)"}
RAW = paths.RAW / "macro"
LICENCES = {
    "fedgsw": "Federal Reserve Board staff research data (public domain; cite Gurkaynak, Sack and Wright 2007)",
    "fedtips": "Federal Reserve Board staff research data (public domain; cite Gurkaynak, Sack and Wright 2010)",
    "fedh15": "Federal Reserve Board H.15 (public domain)",
    "fedebp": "Federal Reserve Board FEDS Notes data (public domain; cite Gilchrist and Zakrajsek 2012)",
    "fedsloos": "Federal Reserve Board SLOOS (public domain)",
    "nyfed": "Federal Reserve Bank of New York reference rates (free use with attribution; see its terms of use)",
    "boeiadb": "Bank of England statistics (Open Government Licence style terms; attribution)",
    "boecurve": "Bank of England yield curves (Open Government Licence style terms; attribution)",
    "boj": "Bank of Japan statistics (free use with source attribution)",
    "chicagofed": "Federal Reserve Bank of Chicago NFCI (free use with attribution)",
    "oecdsdmx": "OECD data: CC BY 4.0",
    "bisflows": "BIS statistics: free use with attribution (bis.org terms)",
    "cot": "CFTC Commitments of Traders (US government data, public domain)",
    "breadth": "Derived from the stored company prices (inherits their licences)",
    "bocq": "Bank of Canada: free use with attribution (bankofcanada.ca/terms)",
    "shiller": "Robert J. Shiller online data (free; cite Shiller, Irrational Exuberance; no warranty)",
    "ecbcs": "European Commission (DG ECFIN) business and consumer surveys: reuse with attribution (Commission Decision 2011/833/EU)",
    "eurostat": "Eurostat: reuse with attribution (Commission Decision 2011/833/EU)",
    "chinabond": "ChinaBond (CCDC) government bond yield curve: no terms of use found on its sites; used with the user's approval of 2026-12-15",
}

FED = "https://www.federalreserve.gov"
H15_PACKAGE = (f"{FED}/datadownload/Output.aspx?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78&lastobs=&from=&to="
               "&filetype=csv&label=include&layout=seriescolumn&type=package")
BOE_CURVES = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves"
OECD = "https://sdmx.oecd.org/public/rest/data"
# one all-area OECD download per pull: (dataflow, key with the area left empty, the dimension that tells series apart)
PULLS = {
    "CLI": ("OECD.SDD.STES,DSD_STES@DF_CLI,", ".M.LI+BCICP+CCICP...AA...H", "MEASURE"),
    "RETAIL": ("OECD.SDD.STES,DSD_STES@DF_INDSERV,", ".M.TOVM.IX.G47.Y._Z..", "MEASURE"),
}


def _cached(name: str, url: str, max_age_h: float = 20, check=None, **kw) -> Path:
    """data/raw/macro/<name>, downloaded again when older than max_age_h; written via a temp file and rename."""
    path = RAW / name
    if path.exists() and time.time() - path.stat().st_mtime < max_age_h * 3600:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = requests.get(url, headers=HEADERS, timeout=300, **kw)
        r.raise_for_status()
        if check is not None and not check(r.content):
            raise ValueError(f"{name}: unexpected reply ({r.content[:80]!r})")
    except (requests.RequestException, ValueError):
        if path.exists():  # the source is down or changed: keep the stored copy (completion shows the lag)
            return path
        raise
    tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
    tmp.write_bytes(r.content)
    tmp.replace(path)
    return path


def _col(df: pd.DataFrame, code: str, what: str) -> pd.Series:
    if code not in df:
        raise NoData(f"{what}: no column {code}")
    s = pd.to_numeric(df[code], errors="coerce").dropna()
    if s.empty:
        raise NoData(f"{what} {code}: no observations")
    return s.sort_index()


# ---- Federal Reserve Board ----

@lru_cache(maxsize=None)
def _fed_curve(name: str) -> pd.DataFrame:
    """feds200628.csv (nominal) or feds200805.csv (TIPS): notes, then a 'Date,...' header line."""
    file = {"gsw": "feds200628.csv", "tips": "feds200805.csv"}[name]
    text = _cached(file, f"{FED}/data/yield-curve-tables/{file}", check=lambda b: b"\nDate," in b[:20000]
                   ).read_text(errors="replace")
    df = pd.read_csv(io.StringIO(text[text.index("\nDate,") + 1:]), na_values=["NA", ""])
    df.index = pd.to_datetime(df.pop("Date"))
    return df


def fetch_fedgsw(source_code: str, kind: str = "") -> pd.Series:
    return _col(_fed_curve("gsw"), source_code, "Fed zero-coupon curve")


def fetch_fedtips(source_code: str, kind: str = "") -> pd.Series:
    return _col(_fed_curve("tips"), source_code, "Fed TIPS curve")


@lru_cache(maxsize=None)
def _h15() -> pd.DataFrame:
    """The H.15 Treasury constant-maturity package: five label rows, then 'Time Period' and one column per series.
    The Fed retires the Data Download Program's packages on 2027-03-31 (known issue src-fed-ddp-retirement)."""
    path = _cached("h15_cmt.csv", H15_PACKAGE, check=lambda b: b.startswith(b'"Series Description"'))
    df = pd.read_csv(path, skiprows=5, na_values=["ND", "NC", ""])
    df.index = pd.to_datetime(df.pop("Time Period"))
    return df


def fetch_fedh15(source_code: str, kind: str = "") -> pd.Series:
    return _col(_h15(), source_code, "Fed H.15")


def fetch_fedebp(source_code: str, kind: str = "") -> pd.Series:
    df = pd.read_csv(_cached("ebp.csv", f"{FED}/econres/notes/feds-notes/ebp_csv.csv",
                             check=lambda b: b.startswith(b"date,")))
    idx = pd.to_datetime(df["date"]).dt.to_period("M").dt.to_timestamp(how="end").dt.normalize()
    return _col(df.set_index(idx), source_code, "Fed excess bond premium")


@lru_cache(maxsize=None)
def _sloos() -> dict[str, pd.Series]:
    """SLOOS release as the DDP's compact SDMX-ML: <kf:Series SERIES_NAME=...> with <frb:Obs TIME_PERIOD OBS_VALUE>."""
    path = _cached("sloos.zip", f"{FED}/datadownload/Output.aspx?rel=SLOOS&filetype=zip", max_age_h=24 * 7,
                   check=lambda b: b[:2] == b"PK")
    with zipfile.ZipFile(path) as z:
        text = z.read("SLOOS_data.xml").decode("utf-8")
    out = {}
    for m in re.finditer(r'<kf:Series ([^>]*)>(.*?)</kf:Series>', text, flags=re.S):
        name = re.search(r'SERIES_NAME="([^"]*)"', m.group(1)).group(1)
        obs = re.findall(r'<frb:Obs [^>]*?OBS_VALUE="([^"]*)" TIME_PERIOD="([^"]*)"', m.group(2))
        out[name] = pd.Series({pd.Timestamp(d): v for v, d in obs})
    return out


def fetch_fedsloos(source_code: str, kind: str = "") -> pd.Series:
    s = _sloos().get(source_code)
    if s is None:
        raise NoData(f"SLOOS: no series {source_code}")
    return pd.to_numeric(s, errors="coerce").dropna().sort_index()


# ---- Federal Reserve Bank of New York ----

def fetch_nyfed(source_code: str, kind: str = "") -> pd.Series:
    start = {"secured/sofr": "2018-04-01", "unsecured/effr": "2000-07-01"}.get(source_code, "2000-01-01")
    url = (f"https://markets.newyorkfed.org/api/rates/{source_code}/search.json?startDate={start}"
           f"&endDate={date.today():%Y-%m-%d}")
    path = _cached(f"nyfed_{source_code.replace('/', '_')}.json", url, check=lambda b: b.lstrip().startswith(b"{"))
    rates = json.loads(path.read_text()).get("refRates", [])
    s = pd.Series({pd.Timestamp(r["effectiveDate"]): r.get("percentRate") for r in rates}, dtype="float64")
    if s.dropna().empty:
        raise NoData(f"NY Fed {source_code}: no observations")
    return s.dropna().sort_index()


# ---- Bank of England ----

def fetch_boeiadb(source_code: str, kind: str = "") -> pd.Series:
    url = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Jan/1963"
           f"&Dateto=now&SeriesCodes={source_code}&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
    path = _cached(f"boe_{source_code}.csv", url, check=lambda b: b.startswith(b"DATE,"))
    df = pd.read_csv(path)
    df.index = pd.to_datetime(df.pop("DATE"), format="%d %b %Y")
    return _col(df, source_code, "Bank of England")


def _boe_sheet(z: zipfile.ZipFile, member: str) -> pd.DataFrame:
    """The '4. spot curve' sheet: maturities (years) in the row labelled 'years:', then one row per day."""
    x = pd.ExcelFile(io.BytesIO(z.read(member)))
    sheet = next(s for s in x.sheet_names if "spot curve" in s.lower() and "short" not in s.lower())
    raw = pd.read_excel(x, sheet_name=sheet, header=None)
    hdr = next(i for i in range(min(len(raw), 15)) if str(raw.iat[i, 0]).strip().lower().startswith("years"))
    cols = [f"{float(v):g}" if pd.notna(v) else None for v in raw.iloc[hdr, 1:]]
    body = raw.iloc[hdr + 1:]
    body = body[pd.to_datetime(body[0], errors="coerce", format="mixed").notna()]
    df = pd.DataFrame(body.iloc[:, 1:].to_numpy(dtype=float, na_value=float("nan")),
                      index=pd.to_datetime(body[0], format="mixed").to_numpy(), columns=cols)
    return df.loc[:, [c for c in df.columns if c is not None]]


@lru_cache(maxsize=None)
def _boe_curve(which: str) -> pd.DataFrame:
    """Archive (glc<which>ddata.zip, every file in it, refreshed weekly) plus the current month
    (latest-yield-curve-data.zip, daily). Parsing the archive takes minutes, so it is kept as parquet."""
    arch = _cached(f"boe_glc{which}ddata.zip", f"{BOE_CURVES}/glc{which}ddata.zip", max_age_h=24 * 7,
                   check=lambda b: b[:2] == b"PK")
    parsed = RAW / f"boe_glc{which}_spot.parquet"
    if not parsed.exists() or parsed.stat().st_mtime < arch.stat().st_mtime:
        with zipfile.ZipFile(arch) as z:
            parts = [_boe_sheet(z, n) for n in z.namelist() if n.lower().endswith(".xlsx")]
        df = pd.concat(parts).sort_index()
        df = df[~df.index.duplicated(keep="last")]
        tmp = parsed.with_name(f"{parsed.name}.{os.getpid()}.part")
        df.to_parquet(tmp)
        tmp.replace(parsed)
    df = pd.read_parquet(parsed)
    latest = _cached("boe_latest_yield_curve.zip", f"{BOE_CURVES}/latest-yield-curve-data.zip",
                     check=lambda b: b[:2] == b"PK")
    with zipfile.ZipFile(latest) as z:
        cur = [n for n in z.namelist() if n.lower().startswith(f"glc {which} daily data current month")]
        if cur:
            df = pd.concat([df, _boe_sheet(z, cur[0])]).sort_index()
            df = df[~df.index.duplicated(keep="last")]
    return df


def fetch_boecurve(source_code: str, kind: str = "") -> pd.Series:
    which, years = source_code.split(":")
    return _col(_boe_curve(which), f"{float(years):g}", f"Bank of England {which} curve")


# ---- Bank of Japan ----

def fetch_boj(source_code: str, kind: str = "") -> pd.Series:
    """BoJ time-series API (stat-search.boj.or.jp/api/v1): CSV pages with SURVEY_DATES (YYYYMMDD) and VALUES."""
    db, code = source_code.split(":")
    path = RAW / f"boj_{db}_{code}.csv"
    if not path.exists() or time.time() - path.stat().st_mtime > 20 * 3600:
        rows, pos = [], ""
        for _ in range(200):
            url = (f"https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=csv&lang=en&db={db}&code={code}"
                   f"&startDate=195001{'&startPosition=' + pos if pos else ''}")
            r = requests.get(url, headers=HEADERS, timeout=120)
            r.raise_for_status()
            lines = r.text.splitlines()
            if not lines or lines[0].strip() != "STATUS,200":
                raise NoData(f"BoJ {source_code}: {lines[:3]}")
            nxt = next((ln.split(",", 1)[1].strip() for ln in lines if ln.startswith("NEXTPOSITION,")), "")
            start = next(i for i, ln in enumerate(lines) if ln.startswith("SERIES_CODE,"))
            rows.append(pd.read_csv(io.StringIO("\n".join(lines[start:])), dtype=str))
            if not nxt:
                break
            pos = nxt
            time.sleep(1.0)
        df = pd.concat(rows)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(tmp, index=False)
        tmp.replace(path)
    df = pd.read_csv(path, dtype=str)
    v = pd.to_numeric(df["VALUES"], errors="coerce")
    idx = pd.to_datetime(df["SURVEY_DATES"], format="%Y%m%d", errors="coerce")
    s = pd.Series(v.to_numpy(), index=idx).dropna()
    s = s[s.index.notna()]
    if s.empty:
        raise NoData(f"BoJ {source_code}: no observations")
    return s.sort_index()


# ---- Federal Reserve Bank of Chicago ----

def fetch_chicagofed(source_code: str, kind: str = "") -> pd.Series:
    path = _cached("nfci.csv", "https://api.data.chicagofed.org/NFCI/nfci-data-series-csv.csv",
                   check=lambda b: b.startswith(b"Friday_of_Week"))
    df = pd.read_csv(path)
    df.index = pd.to_datetime(df.pop("Friday_of_Week"), format="%m/%d/%Y")
    return _col(df, source_code, "Chicago Fed")


# ---- OECD SDMX (all areas per call; the OECD allows 20-60 calls an hour) ----

@lru_cache(maxsize=None)
def _oecd_pull(pull: str) -> pd.DataFrame:
    flow, key, _ = PULLS[pull]
    path = _cached(f"oecd_{pull}.csv", f"{OECD}/{flow}/{key}?format=csvfile",
                   check=lambda b: b.startswith(b"DATAFLOW"))
    return pd.read_csv(path, dtype=str)


def fetch_oecdsdmx(source_code: str, kind: str = "") -> pd.Series:
    pull, area, measure = source_code.split(":")
    df = _oecd_pull(pull)
    df = df[(df["REF_AREA"] == area) & (df[PULLS[pull][2]] == measure)]
    if df.empty:
        raise NoData(f"OECD {source_code}: no rows")
    p = df["TIME_PERIOD"].astype(str)
    idx = pd.PeriodIndex(p, freq="M").to_timestamp(how="end").normalize()
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").to_numpy(), index=idx).dropna()
    return s[~s.index.duplicated(keep="last")].sort_index()


# ---- BIS banking flows and international debt securities (extract written by `bulk bis_flows`) ----

@lru_cache(maxsize=None)
def _bis_flows() -> pd.DataFrame:
    path = RAW.parent / "bis" / "flows.parquet"
    if not path.exists():
        raise NoData("BIS flows extract missing: run `python -m country_data bulk bis_flows`")
    return pd.read_parquet(path)


def fetch_bisflows(source_code: str, kind: str = "") -> pd.Series:
    df = _bis_flows()
    df = df[df["KEY"] == source_code]
    if df.empty:
        raise NoData(f"BIS flows: no series {source_code}")
    idx = pd.PeriodIndex(df["TIME_PERIOD"].str.replace("-Q", "Q"), freq="Q").to_timestamp(how="end").normalize()
    return pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").to_numpy(), index=idx).dropna().sort_index()


# ---- CFTC Commitments of Traders (tables written by `bulk cot`) ----

@lru_cache(maxsize=None)
def _cot(report: str) -> pd.DataFrame:
    path = RAW.parents[1] / "curated" / "positioning" / f"cot_{report}.parquet"
    if not path.exists():
        raise NoData(f"CFTC {report} table missing: run `python -m country_data bulk cot`")
    return pd.read_parquet(path)


def fetch_cot(source_code: str, kind: str = "") -> pd.Series:
    report, code, group = source_code.split(":")
    df = _cot(report)
    df = df[df["code"] == code]
    long_, short = f"{group}_positions_long_all", f"{group}_positions_short_all"
    if df.empty or long_ not in df:
        raise NoData(f"CFTC {source_code}: no rows")
    s = pd.Series((df[long_] - df[short]).to_numpy(), index=pd.DatetimeIndex(df["date"]))
    return s.dropna().sort_index()


# ---- market breadth (table written by `bulk breadth`) ----

@lru_cache(maxsize=None)
def _breadth() -> pd.DataFrame:
    path = RAW.parents[1] / "curated" / "equity" / "breadth.parquet"
    if not path.exists():
        raise NoData("breadth table missing: run `python -m country_data bulk breadth`")
    return pd.read_parquet(path)


def fetch_breadth(source_code: str, kind: str = "") -> pd.Series:
    iso, col = source_code.split(":")
    df = _breadth()
    df = df[df["iso3"] == iso]
    if df.empty or col not in df:
        raise NoData(f"breadth {source_code}: no rows")
    return pd.Series(df[col].to_numpy(), index=pd.DatetimeIndex(df["month"])).dropna().sort_index()


def fetch_bocq(source_code: str, kind: str = "") -> pd.Series:
    """Quarterly Valet series (the Senior Loan Officer Survey) are dated at the quarter's first day: move them to its
    end, like every other quarterly series in the store."""
    from country_data.sources.national import fetch_boc
    s = fetch_boc(source_code, kind)
    s.index = pd.DatetimeIndex(s.index).to_period("Q").to_timestamp(how="end").normalize()
    return s[~s.index.duplicated(keep="last")]


# ---- Shiller US stock market data ----

@lru_cache(maxsize=None)
def _shiller() -> pd.DataFrame:
    """ie_data.xls, sheet 'Data': Date as yyyy.mm (October is yyyy.1), P, D, E, ..., CAPE. The file's address on
    shillerdata.com carries a version, so it is read from the page; the old Yale copy stopped in 2023."""
    path = RAW / "shiller_ie_data.xls"
    if not path.exists() or time.time() - path.stat().st_mtime > 24 * 7 * 3600:
        page = requests.get("https://shillerdata.com/", headers=HEADERS, timeout=120).text
        m = re.search(r'href="([^"]*ie_data\.xls[^"]*)"', page)
        if not m:
            raise NoData("Shiller: no ie_data.xls link on shillerdata.com")
        url = ("https:" + m.group(1)) if m.group(1).startswith("//") else m.group(1)
        path = _cached("shiller_ie_data.xls", url, max_age_h=0, check=lambda b: b[:4] == b"\xd0\xcf\x11\xe0")
    raw = pd.read_excel(path, sheet_name="Data", header=None, skiprows=7)
    head = [str(v).strip() for v in raw.iloc[0]]
    df = raw.iloc[1:].copy()
    df.columns = [h if h != "nan" else f"col{i}" for i, h in enumerate(head)]
    d = pd.to_numeric(df["Date"], errors="coerce")
    df = df[d.notna()].copy()
    d = d[d.notna()]
    year, month = d.astype(int), ((d - d.astype(int)) * 100).round().astype(int)
    df.index = pd.PeriodIndex.from_fields(year=year, month=month, freq="M").to_timestamp(how="end").normalize()
    return df


def fetch_shiller(source_code: str, kind: str = "") -> pd.Series:
    df = _shiller()
    p, e, dv = (pd.to_numeric(df[c], errors="coerce") for c in ("P", "E", "D"))
    s = {"PE": p / e, "DY": dv / p * 100, "EY": e / p * 100}.get(source_code)
    if s is None:
        s = pd.to_numeric(df[source_code], errors="coerce") if source_code in df else None
    if s is None:
        raise NoData(f"Shiller: no column {source_code}")
    return s.dropna().sort_index()


# ---- European Commission business and consumer surveys ----

EC_BCS_PAGE = ("https://economy-finance.ec.europa.eu/economic-forecast-and-surveys/business-and-consumer-surveys/"
               "download-business-and-consumer-survey-data/time-series_en")


@lru_cache(maxsize=None)
def _ec_bcs() -> pd.DataFrame:
    """main_indicators_sa_nace2.zip: its folder carries the release month (nace2_ecfin_YYMM), so the link is read
    from the download page; sheet MONTHLY, dates in the first column, one column per <area>.<indicator>."""
    path = RAW / "ec_bcs_main.zip"
    if not path.exists() or time.time() - path.stat().st_mtime > 20 * 3600:
        page = requests.get(EC_BCS_PAGE, headers=HEADERS, timeout=120).text
        m = re.search(r'href="([^"]*main_indicators_sa_nace2\.zip)"', page)
        if not m and not path.exists():
            raise NoData("EC surveys: no main_indicators_sa_nace2.zip link on the download page")
        if m:
            path = _cached("ec_bcs_main.zip", m.group(1), max_age_h=0, check=lambda b: b[:2] == b"PK")
    with zipfile.ZipFile(path) as z:
        df = pd.read_excel(io.BytesIO(z.read(z.namelist()[0])), sheet_name="MONTHLY")
    df.index = pd.to_datetime(df.iloc[:, 0], errors="coerce")
    return df[df.index.notna()]


def fetch_ecbcs(source_code: str, kind: str = "") -> pd.Series:
    s = _col(_ec_bcs(), source_code, "EC surveys")
    s.index = s.index.to_period("M").to_timestamp(how="end").normalize()
    return s


# ---- Eurostat (JSON-stat, one series per query) ----

def fetch_eurostat(source_code: str, kind: str = "") -> pd.Series:
    """source_code is '<dataset>?<dimension filters>' fixing every dimension but time. The euro area is EA21 since
    Bulgaria joined on 2026-01-01 (EA20 series stop at 2025Q4); EA21 data are back-calculated to 1999."""
    url = f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{source_code}&format=JSON&lang=EN"
    j = requests.get(url, headers=HEADERS, timeout=120).json()
    if "size" not in j:
        raise NoData(f"Eurostat {source_code}: {str(j.get('error', j))[:120]}")
    ids, size = j["id"], j["size"]
    if any(n != 1 for d, n in zip(ids, size) if d != "time"):
        raise NoData(f"Eurostat {source_code}: more than one series ({dict(zip(ids, size))})")
    inv = {i: k for k, i in j["dimension"]["time"]["category"]["index"].items()}
    pts = {inv[int(k)]: v for k, v in j.get("value", {}).items() if v is not None}
    if not pts:
        raise NoData(f"Eurostat {source_code}: no observations")
    p = pd.Series(pts)
    freq = "Q" if p.index.str.contains("-Q").all() else "M" if p.index.str.match(r"^\d{4}-\d{2}$").all() else "Y"
    idx = pd.PeriodIndex(p.index.str.replace("-Q", "Q"), freq=freq).to_timestamp(how="end").normalize()
    return pd.Series(p.to_numpy(dtype=float), index=idx).sort_index()


# ---- ChinaBond (CCDC) government bond yield curve ----
# yield.chinabond.com.cn answers one keyless POST per day with the whole fitted curve as [[years, yield %], ...]
# (0 to 30 years in 2006, to 50 years now); a non-trading day answers [], and so does every day before March 2006.
# Month-end curves only: the last trading day of each finished month, dated at the calendar month end like every
# monthly series in the store. One request every few seconds; each day's reply is kept for good under
# raw/macro/chinabond/<date>.json (a past day never changes), so a stopped run resumes where it was.
CB_URL = "https://yield.chinabond.com.cn/cbweb-mn/yc/searchYc"
CB_GOVT = "2c9081e50a2f9606010a3068cae70001"  # "ChinaBond Government Bond Yield Curve (YTM)"
CB_FIRST_MONTH = "2006-01"
CB_PAUSE = 4.0  # seconds between requests
CB_LOOKBACK = 10  # days searched back from a month end for its last trading day (Spring Festival can close a week)


def _cb_day(day: date) -> list:
    path = RAW / "chinabond" / f"{day:%Y-%m-%d}.json"
    if path.exists():
        return json.loads(path.read_text())
    if day >= date.today():
        raise ValueError(f"ChinaBond: {day} is not a finished day")
    query = (f"xyzSelect=txy&&workTimes={day:%Y-%m-%d}&&dxbj=0&&qxll=0,&&yqqxN=N&&yqqxK=K&&ycDefIds={CB_GOVT},"
             "&&wrjxCBFlag=0&&locale=en_US")
    waits = (CB_PAUSE, 30, 60, 120, 240, 300)  # a timeout or lost connection (also a Wi-Fi switch) is tried again for
    for attempt, wait in enumerate(waits):       # about 12 minutes; any other error stops the run
        time.sleep(wait)
        try:
            r = requests.post(f"{CB_URL}?{query}", headers=HEADERS, timeout=90)
            break
        except (requests.Timeout, requests.ConnectionError):
            if attempt == len(waits) - 1:
                raise
    r.raise_for_status()
    reply = r.json()  # an HTML page (a block or a changed site) raises here and nothing is cached
    curve = [c for c in reply if c.get("ycDefId") == CB_GOVT]
    points = (curve[0].get("seriesData") or []) if curve else []
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(points))
    tmp.replace(path)
    return points


@lru_cache(maxsize=None)
def _cb_month_ends() -> pd.DataFrame:
    """Rows: calendar month ends from 2006 to the last finished month; columns: maturity in years (rounded to 4 dp)."""
    rows = {}
    for month in pd.period_range(CB_FIRST_MONTH, pd.Period(date.today(), "M") - 1, freq="M"):
        end = month.to_timestamp(how="end").date()
        for back in range(CB_LOOKBACK + 1):
            points = _cb_day(end - timedelta(days=back))
            if points:
                rows[pd.Timestamp(end)] = {round(float(t), 4): float(y) for t, y in points}
                break
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()


def fetch_chinabond(source_code: str, kind: str = "") -> pd.Series:
    """source_code: maturity in years ("0.25", "10"). Values in percent, month end."""
    df = _cb_month_ends()
    years = round(float(source_code), 4)
    if years not in df.columns:
        raise NoData(f"ChinaBond: no {source_code}-year point")
    return df[years].dropna()
