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
  boeccs     "Corporate annex|How has the availability of credit ...|Past three months"
                                      BoE Credit Conditions Survey net balance (sheet|question|horizon), quarterly from 2007Q2
  eqval      "IND:earn_yield"         bottom-up aggregate earnings yield and P/E from stored filings and prices, monthly
  bbklinker  "real:10", "bei:10"     German inflation-linked Bunds (Bundesbank yields by ISIN): 10-year real yield and breakeven
  rbibls     "demand", "terms"       RBI Bank Lending Survey, All Sectors net response (no catalogue row: issue src-rbi-bls-403)
  gdpnow     "gdp"                    Atlanta Fed GDPNow nowcast of the quarter being forecast, by forecast date
  fedkw      "THREEFYTP1000.B"        Fed Kim-Wright model: term premium on the 10-year zero-coupon yield, daily
  riksbank   "SEGVB10YC"              Riksbank SWEA API: Swedish government bond yields, daily
  norgesbank "B.10Y.GBON"              Norges Bank SDMX API: Norwegian government bond yields, daily
  pbcbs      "loan_demand"            PBoC bankers survey annex tables (PDF): overall loan demand, loan approval and other indices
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
  euklems    "DE:TOT:LP1_G"           EU KLEMS & INTANProd growth accounts (`bulk euklems`), <area>:<industry>:<variable>, or
                                      <variable>/<variable> for a ratio in per cent; annual 1995-2021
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

import numpy as np
import pandas as pd
import requests

from country_data.sources.yahoo import NoData
from country_data.core import paths

HEADERS = {"User-Agent": "Mozilla/5.0 (country-data-research-pipeline/0.1)"}
RAW = paths.RAW / "macro"
LICENCES = {
    "fedgsw": "Federal Reserve Board staff research data (public domain; cite Gurkaynak, Sack and Wright 2007)",
    "fedtips": "Federal Reserve Board staff research data (public domain; cite Gurkaynak, Sack and Wright 2010)",
    "fedkw": "Federal Reserve Board staff research data (public domain; cite Kim and Wright 2005)",
    "pbcbs": "People's Bank of China bankers' survey (pbc.gov.cn quarterly reports): website legal notice not readable (script link); terms unverified",
    "riksbank": "Sveriges Riksbank open data (SWEA API): free reuse, state 'Sveriges riksbank' and the date as source",
    "norgesbank": "Norges Bank open data (data.norges-bank.no SDMX API): licence text not found on its open-data page",
    "fedh15": "Federal Reserve Board H.15 (public domain)",
    "fedebp": "Federal Reserve Board FEDS Notes data (public domain; cite Gilchrist and Zakrajsek 2012)",
    "fedsloos": "Federal Reserve Board SLOOS (public domain)",
    "nyfed": "Federal Reserve Bank of New York reference rates (free use with attribution; see its terms of use)",
    "boeiadb": "Bank of England statistics (Open Government Licence style terms; attribution)",
    "boecurve": "Bank of England yield curves (Open Government Licence style terms; attribution)",
    "boeccs": "Bank of England Credit Conditions Survey (Open Government Licence style terms; attribution)",
    "rbibls": "Reserve Bank of India, Bank Lending Survey (rbi.org.in: reproduce accurately, acknowledge the RBI)",
    "gdpnow": "Federal Reserve Bank of Atlanta GDPNow (atlantafed.org): free with attribution; commercial use not stated",
    "boj": "Bank of Japan statistics (free use with source attribution)",
    "bbklinker": "Deutsche Bundesbank statistics (free use with source attribution)",
    "chicagofed": "Federal Reserve Bank of Chicago NFCI (free use with attribution)",
    "oecdsdmx": "OECD data: CC BY 4.0",
    "bisflows": "BIS statistics: free use with attribution (bis.org terms)",
    "cot": "CFTC Commitments of Traders (US government data, public domain)",
    "breadth": "Derived from the stored company prices (inherits their licences)",
    "bocq": "Bank of Canada: free use with attribution (bankofcanada.ca/terms)",
    "shiller": "Robert J. Shiller online data (free; cite Shiller, Irrational Exuberance; no warranty)",
    "ecbcs": "European Commission (DG ECFIN) business and consumer surveys: reuse with attribution (Commission Decision 2011/833/EU)",
    "euklems": "EU KLEMS & INTANProd 2025 release (Luiss Lab of European Economics): free, cite Bontadini et al. 2023; no licence text found",
    "eurostat": "Eurostat: reuse with attribution (Commission Decision 2011/833/EU)",
    "eqval": "Derived from the stored company filings and prices (inherits their licences)",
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
    """feds200628.csv (nominal), feds200805.csv (TIPS) or feds200533.csv (Kim-Wright three-factor model: fitted
    yields and term premia): notes, then a 'Date,...' header line."""
    file = {"gsw": "feds200628.csv", "tips": "feds200805.csv", "kw": "feds200533.csv"}[name]
    text = _cached(file, f"{FED}/data/yield-curve-tables/{file}", check=lambda b: b"\nDate," in b[:20000]
                   ).read_text(errors="replace")
    df = pd.read_csv(io.StringIO(text[text.index("\nDate,") + 1:]), na_values=["NA", ""])
    df.index = pd.to_datetime(df.pop("Date"))
    return df


def fetch_fedgsw(source_code: str, kind: str = "") -> pd.Series:
    return _col(_fed_curve("gsw"), source_code, "Fed zero-coupon curve")


def fetch_fedtips(source_code: str, kind: str = "") -> pd.Series:
    return _col(_fed_curve("tips"), source_code, "Fed TIPS curve")


def fetch_fedkw(source_code: str, kind: str = "") -> pd.Series:
    """Kim-Wright three-factor model, e.g. THREEFYTP1000.B = term premium on the 10-year zero-coupon yield (pp)."""
    return _col(_fed_curve("kw"), source_code, "Fed Kim-Wright model")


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


def _boe_sheet(z: zipfile.ZipFile, member: str, short: bool = False) -> pd.DataFrame:
    """The '4. spot curve' sheet (or, short=True, '3. spot, short end': monthly maturities to 5 years): maturities
    (years) in the row labelled 'years:', then one row per day."""
    x = pd.ExcelFile(io.BytesIO(z.read(member)))
    spots = [s for s in x.sheet_names if "spot" in s.lower()]
    # the OIS 2009-15 workbook has one spot sheet, with monthly maturities from 1 month: use it for the short end too
    sheet = next((s for s in spots if ("short" in s.lower()) == short), spots[0] if short and len(spots) == 1 else None)
    if sheet is None:
        raise NoData(f"BoE {member}: no {'short-end ' if short else ''}spot curve sheet in {x.sheet_names}")
    raw = pd.read_excel(x, sheet_name=sheet, header=None)
    hdr = next(i for i in range(min(len(raw), 15)) if str(raw.iat[i, 0]).strip().lower().startswith("years"))
    cols = [f"{float(v):g}" if pd.notna(v) else None for v in raw.iloc[hdr, 1:]]
    body = raw.iloc[hdr + 1:]
    body = body[pd.to_datetime(body[0], errors="coerce", format="mixed").notna()]
    df = pd.DataFrame(body.iloc[:, 1:].to_numpy(dtype=float, na_value=float("nan")),
                      index=pd.to_datetime(body[0], format="mixed").to_numpy(), columns=cols)
    return df.loc[:, [c for c in df.columns if c is not None]]


@lru_cache(maxsize=None)
def _boe_curve(which: str, short: bool = False) -> pd.DataFrame:
    """Archive (glc<which>ddata.zip, or oisddata.zip for the OIS curve; every file in it, refreshed weekly) plus the
    current month (latest-yield-curve-data.zip, daily). Parsing the archive takes minutes, so it is kept as parquet."""
    name = "oisddata.zip" if which == "ois" else f"glc{which}ddata.zip"
    arch = _cached(f"boe_{name}", f"{BOE_CURVES}/{name}", max_age_h=24 * 7, check=lambda b: b[:2] == b"PK")
    parsed = RAW / f"boe_glc{which}_spot{'_short' if short else ''}.parquet"
    if not parsed.exists() or parsed.stat().st_mtime < arch.stat().st_mtime:
        with zipfile.ZipFile(arch) as z:
            parts = [_boe_sheet(z, n, short) for n in z.namelist() if n.lower().endswith(".xlsx")]
        df = pd.concat(parts).sort_index()
        df = df[~df.index.duplicated(keep="last")]
        tmp = parsed.with_name(f"{parsed.name}.{os.getpid()}.part")
        df.to_parquet(tmp)
        tmp.replace(parsed)
    df = pd.read_parquet(parsed)
    latest = _cached("boe_latest_yield_curve.zip", f"{BOE_CURVES}/latest-yield-curve-data.zip",
                     check=lambda b: b[:2] == b"PK")
    with zipfile.ZipFile(latest) as z:
        prefix = "ois daily data current month" if which == "ois" else f"glc {which} daily data current month"
        cur = [n for n in z.namelist() if n.lower().startswith(prefix)]
        if cur:
            df = pd.concat([df, _boe_sheet(z, cur[0], short)]).sort_index()
            df = df[~df.index.duplicated(keep="last")]
    return df


def fetch_boecurve(source_code: str, kind: str = "") -> pd.Series:
    """'<curve>:<years>', e.g. nominal:10. '<curve>_short:<years>' reads the short-end sheet (monthly maturities, e.g.
    ois_short:0.25 for 3 months). A trailing '@M' gives monthly averages dated at month end, complete months only."""
    code, monthly = source_code.removesuffix("@M"), source_code.endswith("@M")
    which, years = code.split(":")
    short = which.endswith("_short")
    which = which.removesuffix("_short")
    s = _col(_boe_curve(which, short), f"{float(years):g}", f"Bank of England {which} curve")
    if monthly:
        last = s.index.max()
        s = s.resample("ME").mean().dropna()
        if last < last + pd.offsets.BMonthEnd(0):  # the latest month is not complete yet
            s = s[s.index < last.to_period("M").to_timestamp(how="end").normalize()]
    return s


def _boe_ccs_file() -> Path:
    """The newest Credit Conditions Survey annex workbook (each holds every quarter from 2007Q2), found from the newest
    quarter's results page; looked for again after a week."""
    path = RAW / "boe_ccs_annex.xlsx"
    if path.exists() and time.time() - path.stat().st_mtime < 24 * 7 * 3600:
        return path
    now = pd.Timestamp.today().to_period("Q")
    for k in range(6):
        q = now - k
        try:
            r = requests.get(f"https://www.bankofengland.co.uk/credit-conditions-survey/{q.year}/{q.year}-q{q.quarter}",
                             headers=HEADERS, timeout=60)
        except requests.RequestException:
            break
        m = re.search(r'href="([^"]*annex[^"]*\.xlsx)"', r.text, re.I) if r.status_code == 200 else None
        if m:
            url = m.group(1) if m.group(1).startswith("http") else "https://www.bankofengland.co.uk" + m.group(1)
            return _cached(path.name, url, max_age_h=0, check=lambda b: b[:2] == b"PK")
        time.sleep(1.0)
    if path.exists():  # no newer page found: keep the stored workbook (completion shows the lag)
        return path
    raise NoData("BoE Credit Conditions Survey: no annex workbook found in the last six quarters")


@lru_cache(maxsize=None)
def _boe_ccs_sheet(sheet: str) -> pd.DataFrame:
    return pd.read_excel(_boe_ccs_file(), sheet_name=sheet, header=None)


def fetch_boeccs(source_code: str, kind: str = "") -> pd.Series:
    """'<sheet>|<question, as its row starts>|<Past three months or Next three months>' -> net percentage balance,
    dated at the end of the quarter after the survey quarter: a round is run in its quarter and published early in
    the next (2026 Q3 on 9 Oct 2026), so an as-of join never reads it before release (known issue period-end-labels)."""
    sheet, question, horizon = source_code.split("|")
    raw = _boe_ccs_sheet(next(n for n in pd.ExcelFile(_boe_ccs_file()).sheet_names if n.strip() == sheet.strip()))
    qrow = next(i for i in range(len(raw)) if sum(str(v).strip() in ("Q1", "Q2", "Q3", "Q4") for v in raw.iloc[i]) > 8)
    years = pd.to_numeric(raw.iloc[qrow - 1], errors="coerce").ffill()
    starts = [i for i in range(qrow + 1, len(raw)) if str(raw.iat[i, 0]).strip().startswith(question.strip())]
    if len(starts) != 1:
        raise NoData(f"BoE CCS {sheet}: question found {len(starts)} times: {question[:60]}")
    row = next((i for i in range(starts[0], min(starts[0] + 3, len(raw)))
                if str(raw.iat[i, 1]).strip().lower() == horizon.strip().lower()), None)
    if row is None:
        raise NoData(f"BoE CCS {sheet}: no '{horizon}' row for: {question[:60]}")
    cols = [c for c in raw.columns if str(raw.iat[qrow, c]).strip() in ("Q1", "Q2", "Q3", "Q4") and pd.notna(years[c])]
    idx = pd.PeriodIndex([f"{int(years[c])}{raw.iat[qrow, c].strip()}" for c in cols], freq="Q")
    s = pd.Series(pd.to_numeric(raw.loc[row, cols], errors="coerce").to_numpy(),
                  index=(idx + 1).to_timestamp(how="end").normalize()).dropna()
    if s.empty:
        raise NoData(f"BoE CCS {sheet}: no values for: {question[:60]}")
    return s.sort_index()


# ---- RBI Bank Lending Survey (one HTML release page per quarterly round) ----

RBI_BLS_LIST = "https://www.rbi.org.in/Scripts/QuarterlyPublications.aspx?head=Bank%20Lending%20Survey"
RBI_BLS_PAGE = "https://www.rbi.org.in/Scripts/PublicationsView.aspx?id={id}"
RBI_BLS_TABLE = {"demand": 1, "terms": 2}  # Table 1 loan demand, Table 2 loan terms and conditions (net responses)


def _rbi_bls_releases() -> dict[str, str]:
    """Release id -> title ("Bank Lending Survey for Q2:2026-27") for every round in the publication archive. The
    archive lists one calendar quarter at a time through the page's own year/quarter form, so this posts that form
    once per quarter (a pause between requests); the list is kept a week in data/raw/macro/rbi_bls/releases.json."""
    path = RAW / "rbi_bls" / "releases.json"
    if path.exists() and time.time() - path.stat().st_mtime < 7 * 86400:
        return json.loads(path.read_text())
    ses = requests.Session()
    ses.headers.update(HEADERS)
    page = ses.get(RBI_BLS_LIST, timeout=60)
    page.raise_for_status()
    link = re.compile(r"PublicationsView\.aspx\?id=(\d+)>\s*(Bank Lending Survey[^<]*?)\s*<", re.I)
    found = dict(link.findall(page.text))
    form = dict(re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page.text))
    for year in sorted({int(y) for y in re.findall(r'id="btn(\d{4})"', page.text)}):
        for q in range(1, 5):
            time.sleep(1.0)
            r = ses.post(RBI_BLS_LIST, timeout=60,
                         data={**form, "hdnYear": str(year), "hdnperiod": str(q), "UsrFontCntr$btn": ""})
            r.raise_for_status()
            found.update(link.findall(r.text))
    if not found:
        raise NoData("RBI Bank Lending Survey: no releases listed")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1, sort_keys=True))
    return found


def _rbi_quarter_end(label: str) -> pd.Timestamp:
    """RBI fiscal quarter 'Q2:2026-27' (April-March year) -> the calendar quarter's last day (2026-09-30)."""
    q, fy = re.fullmatch(r"Q([1-4]):(\d{4})-\d{2}", label).groups()
    return pd.Period(f"{int(fy) + (1 if q == '4' else 0)}Q{(int(q) % 4) + 1}", freq="Q").end_time.normalize()


def rbi_bls_value(page: str, table: int, quarter: str) -> float | None:
    """The All Sectors net response for the assessed quarter in Table <table> of one release page, or None. The
    table's first quarter labels name its columns (previous round's assessment, this round's assessment, ...)."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " | ", re.sub(r"(?s)<script.*?</script>|<style.*?</style>", "", page)))
    start = text.find(f"Table {table}:")
    if start < 0:
        return None
    end = text.find(f"Table {table + 1}:", start)
    seg = text[start:end if end > 0 else start + 4000]
    labels = re.findall(r"Q[1-4]:\d{4}-\d{2}\*?", seg)
    row = re.search(r"All Sectors[\s|]*((?:-?\d+(?:\.\d+)?[\s|]*){2,})", seg, re.I)
    if not row or quarter not in labels:
        return None
    values = re.findall(r"-?\d+(?:\.\d+)?", row.group(1))
    i = labels.index(quarter)
    return float(values[i]) if i < len(values) else None


def fetch_rbibls(source_code: str, kind: str = "") -> pd.Series:
    """'demand' or 'terms' -> the All Sectors net response (per cent; positive = more demand, or easier terms) for
    each assessed quarter, dated at the end of the quarter after it: a round assesses its quarter and is published
    early in the next (Q2:2026-27, July-September, on 7 Oct 2026), so an as-of join never reads it before release
    (known issue period-end-labels). Release pages are fetched once and kept (data/raw/macro/rbi_bls/<id>.html)."""
    table = RBI_BLS_TABLE[source_code]
    out = {}
    try:
        releases = _rbi_bls_releases()
    except requests.RequestException:  # the archive refuses (known issue src-rbi-bls-403): use the pages stored by hand
        releases = {}
        for p in (RAW / "rbi_bls").glob("*.html"):
            m = re.search(r"Bank Lending Survey for Q[1-4]:\d{4}-\d{2}", p.read_text(errors="ignore"))
            if m:
                releases[p.stem] = m.group(0)
    for rid, title in releases.items():
        m = re.search(r"Q[1-4]:\d{4}-\d{2}", title)
        if not m:
            continue
        path = RAW / "rbi_bls" / f"{rid}.html"
        if not path.exists():
            time.sleep(1.0)
            r = requests.get(RBI_BLS_PAGE.format(id=rid), headers=HEADERS, timeout=60)
            r.raise_for_status()
            path.write_bytes(r.content)
        v = rbi_bls_value(path.read_text(errors="ignore"), table, m.group(0))
        if v is not None:
            out[_rbi_quarter_end(m.group(0)) + pd.offsets.QuarterEnd(1)] = v
    if not out:
        raise NoData(f"RBI Bank Lending Survey: no '{source_code}' values parsed")
    return pd.Series(out).sort_index()


# ---- People's Bank of China bankers' survey (quarterly PDF reports with an index table annex) ----

PBC_BS_BASE = "https://www.pbc.gov.cn/diaochatongjisi/116219/116227/"
PBC_BS_COLS = ["macro_heat", "monetary_policy", "loan_demand", "loan_demand_mfg", "loan_demand_infra", "loan_demand_large",
               "loan_demand_medium", "loan_demand_small", "loan_approval", "banking_climate", "bank_profit"]


def pbc_bs_table(text: str) -> pd.DataFrame:
    """The annex table of one report ('2022.Q4 17.4 68.0 ...', eleven indices in per cent) -> one row per quarter."""
    rows = re.findall(r"(\d{4})\.Q([1-4])((?:\s+-?\d+(?:\.\d+)?){11})(?!\.?\d)", text)
    out = pd.DataFrame([[float(v) for v in vals.split()] for _, _, vals in rows], columns=PBC_BS_COLS)
    out.index = pd.PeriodIndex([f"{y}Q{q}" for y, q, _ in rows], freq="Q")
    return out[~out.index.duplicated(keep="last")]


def _pbc_bs_reports() -> list[str]:
    """Report page paths (newest first) for every bankers' survey report in the PBoC's survey-and-analysis list
    (its plain paged index: index.html, then 11874-2.html ...); the list is kept a week."""
    first = _cached("pbc_bs/list_1.html", PBC_BS_BASE + "index.html", max_age_h=24 * 7).read_text(errors="ignore")
    last = max([int(n) for n in re.findall(r"11874-(\d+)\.html", first)] or [1])
    pages = [first]
    for n in range(2, last + 1):
        if not (RAW / f"pbc_bs/list_{n}.html").exists():
            time.sleep(1.5)
        pages.append(_cached(f"pbc_bs/list_{n}.html", f"{PBC_BS_BASE}11874-{n}.html", max_age_h=24 * 7)
                     .read_text(errors="ignore"))
    out = []
    for page in pages:
        out += [h for h, t in re.findall(r'href="([^"]+/index\.html)"[^>]*>([^<]*)</a>', page) if "银行家问卷调查" in t]
    return list(dict.fromkeys(out))


def fetch_pbcbs(source_code: str, kind: str = "") -> pd.Series:
    """'loan_demand', 'loan_approval', ... (PBC_BS_COLS) -> the bankers' survey index in per cent (above 50 = more
    or easier), one value per survey quarter from the newest report that lists it, dated at the end of the next
    quarter: a round is published in the month after its quarter (2025 Q4 on 23 Jan 2026), so an as-of join never
    reads it before release (known issue period-end-labels). Report pages and PDFs are kept once fetched
    (data/raw/macro/pbc_bs/); text from the PDFs with pypdf."""
    from pypdf import PdfReader
    if source_code not in PBC_BS_COLS:
        raise NoData(f"PBoC bankers' survey: unknown index {source_code}")
    (RAW / "pbc_bs").mkdir(parents=True, exist_ok=True)
    tables = []
    for path in _pbc_bs_reports():
        key = path.strip("/").split("/")[-2]
        page = RAW / "pbc_bs" / f"{key}.html"
        if not page.exists():
            time.sleep(1.5)
            r = requests.get("https://www.pbc.gov.cn" + path, headers=HEADERS, timeout=60)
            r.raise_for_status()
            page.write_bytes(r.content)
        pdfs = re.findall(r'href="([^"]+\.pdf)"', page.read_text(errors="ignore"), re.I)
        if not pdfs:
            continue
        pdf = RAW / "pbc_bs" / f"{key}.pdf"
        gone = pdf.with_suffix(".missing")  # an old report whose PDF link is dead: not asked for again
        if gone.exists():
            continue
        if not pdf.exists():
            time.sleep(1.5)
            url = pdfs[0] if pdfs[0].startswith("http") else "https://www.pbc.gov.cn" + pdfs[0]
            r = requests.get(url, headers=HEADERS, timeout=120)
            if r.status_code == 404:
                gone.write_text(url)
                continue
            r.raise_for_status()
            pdf.write_bytes(r.content)
        try:
            text = "".join(p.extract_text() or "" for p in PdfReader(pdf).pages)
        except Exception:  # an unreadable PDF is skipped; the overlapping annexes of other reports cover its quarters
            continue
        tables.append(pbc_bs_table(text))
    if not tables:
        raise NoData("PBoC bankers' survey: no annex tables parsed")
    # reports are listed newest first: the first table that lists a quarter wins
    t = pd.concat(tables)
    t = t[~t.index.duplicated(keep="first")].sort_index()
    s = t[source_code].dropna()
    s.index = (s.index + 1).to_timestamp(how="end").normalize()
    return s


# ---- Nordic central banks: government bond yields (daily) ----

def fetch_riksbank(source_code: str, kind: str = "") -> pd.Series:
    """SWEA series id (SEGVB2YC, SEGVB5YC, SEGVB10YC: government bonds 2, 5, 10 years) -> daily per cent, from 1987.
    One request per series, kept 20 hours."""
    p = _cached(f"riksbank_{source_code}.json", f"https://api.riksbank.se/swea/v1/Observations/{source_code}/1987-01-01",
                check=lambda b: b[:1] == b"[")
    rows = json.loads(p.read_text())
    s = pd.Series({pd.Timestamp(r["date"]): r["value"] for r in rows if r.get("value") is not None}, dtype=float)
    if s.empty:
        raise NoData(f"Riksbank {source_code}: no observations")
    return s.sort_index()


def fetch_norgesbank(source_code: str, kind: str = "") -> pd.Series:
    """GOVT_GENERIC_RATES key (B.3Y.GBON, B.5Y.GBON, B.10Y.GBON: generic government bond yields) -> daily per cent."""
    p = _cached(f"norgesbank_{source_code}.csv",
                f"https://data.norges-bank.no/api/data/GOVT_GENERIC_RATES/{source_code}?format=csv&startPeriod=1980-01-01",
                check=lambda b: b"TIME_PERIOD" in b[:2000])
    df = pd.read_csv(p, sep=";")
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").to_numpy(), index=pd.to_datetime(df["TIME_PERIOD"]))
    s = s.dropna()
    if s.empty:
        raise NoData(f"Norges Bank {source_code}: no observations")
    return s.sort_index()


# ---- Atlanta Fed GDPNow (one workbook: past quarters' tracking archive and the current quarter's evolution) ----

GDPNOW_URL = ("https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/data/gdpnow/"
              "GDPTrackingModelDataAndForecasts.xlsx")


def gdpnow_series(path: Path) -> pd.Series:
    """Real GDP growth nowcast (% a year, annualised) of the quarter being forecast, one value per forecast date: the
    TrackingArchives sheet for past quarters plus the TrackingHistory sheet (dates across, a 'GDP Nowcast' row) for the
    current one. Dated by the day the nowcast was made, so it is point in time by construction."""
    x = pd.ExcelFile(path)
    a = x.parse("TrackingArchives")[["Forecast Date", "GDP Nowcast"]].dropna()
    s = pd.Series(pd.to_numeric(a["GDP Nowcast"], errors="coerce").to_numpy(), index=pd.to_datetime(a["Forecast Date"]))
    h = x.parse("TrackingHistory", header=None)
    row = next((i for i in range(len(h)) if str(h.iat[i, 1]).strip() == "GDP Nowcast"), None)
    if row is not None:
        cur = pd.Series(pd.to_numeric(h.iloc[row, 2:], errors="coerce").to_numpy(),
                        index=pd.to_datetime(h.iloc[0, 2:], errors="coerce"))
        s = pd.concat([s, cur[cur.index.notna()]])
    s = s.dropna()
    return s[~s.index.duplicated(keep="last")].sort_index()


def fetch_gdpnow(source_code: str, kind: str = "") -> pd.Series:
    """'gdp' -> GDPNow's nowcast by forecast date (see gdpnow_series); the workbook is kept 20 hours."""
    if source_code != "gdp":
        raise NoData(f"GDPNow: unknown series {source_code}")
    s = gdpnow_series(_cached("gdpnow.xlsx", GDPNOW_URL, check=lambda b: b[:2] == b"PK"))
    if s.empty:
        raise NoData("GDPNow: no nowcasts in the workbook")
    return s


# ---- Bottom-up valuations (table written by `bulk valuation`) ----

def fetch_eqval(source_code: str, kind: str = "") -> pd.Series:
    """'<ISO3>:<column>' of data/curated/equity/valuation.parquet (earn_yield, pe, coverage, n), by month end."""
    iso3, col = source_code.split(":")
    path = paths.CURATED / "equity" / "valuation.parquet"
    if not path.exists():
        raise NoData("valuation table missing: run `python -m country_data bulk valuation`")
    df = pd.read_parquet(path)
    df = df[df["iso3"] == iso3]
    if df.empty or col not in df:
        raise NoData(f"valuation: no {col} for {iso3}")
    return pd.Series(df[col].to_numpy(dtype=float), index=pd.to_datetime(df["month"])).dropna().sort_index()


# ---- Deutsche Bundesbank: inflation-linked Federal securities ----

BBK_SSY = "https://api.statistiken.bundesbank.de/rest/data/BBSSY"
# ISIN -> maturity (all pay annual real coupons on 15 April; the Bundesbank's titles show 0,000 for the 0.10% ones)
BBK_LINKERS = {"DE0001030542": ("2023-04-15", 0.1), "DE0001030567": ("2026-04-15", 0.1),
               "DE0001030559": ("2030-04-15", 0.5), "DE0001030583": ("2033-04-15", 0.1),
               "DE0001030575": ("2046-04-15", 0.1)}
BBK_PRICE_ONLY = {"DE0001030575": "A640"}  # linkers with prices but no published yield: ISIN -> security class


def _bbk(key: str) -> pd.Series:
    """One BBSSY series: a few header lines, then 'YYYY-MM-DD,value[,flag]' rows ('.' for no value)."""
    path = _cached(f"bbk_{key}.csv", f"{BBK_SSY}/{key}?format=csv&lang=en", check=lambda b: b"BBSSY" in b[:300])
    rows = re.findall(r"^(\d{4}-\d{2}-\d{2}),([^,\r\n]*)", path.read_text(encoding="utf-8-sig"), re.M)
    v = pd.to_numeric(pd.Series([r[1] for r in rows]), errors="coerce")
    return pd.Series(v.to_numpy(), index=pd.to_datetime([r[0] for r in rows])).dropna().sort_index()


def _real_ytm(clean: float, trade: pd.Timestamp, mat: pd.Timestamp, coupon: float) -> float:
    """ISMA yield of an annual-coupon bond from its real clean price, settling T+2 (reproduces the Bundesbank's yields
    on the 2033 linker to a median 0.000 pp, 99th percentile 0.005 pp, Feb 2021-Dec 2026)."""
    from scipy.optimize import brentq
    settle = trade + pd.offsets.BDay(2)
    nxt = pd.Timestamp(settle.year, mat.month, mat.day)
    nxt = nxt if nxt > settle else pd.Timestamp(settle.year + 1, mat.month, mat.day)
    f = (nxt - settle).days / (nxt - pd.Timestamp(nxt.year - 1, mat.month, mat.day)).days
    t = f + np.arange(mat.year - nxt.year + 1)
    cf = np.full(len(t), coupon)
    cf[-1] += 100
    dirty = clean + coupon * (1 - f)
    return 100 * brentq(lambda y: (cf / (1 + y) ** t).sum() - dirty, -0.5, 0.5)


@lru_cache(maxsize=None)
def _bbk_real10() -> pd.Series:
    """10-year real yield, interpolated linearly in residual maturity between the two linkers bracketing 10 years;
    empty on days without such a pair. A linker's yield is the Bundesbank's (REN) where published, else computed
    from its clean price (KCP; the 2046 linker has prices but no published yield)."""
    cols = {}
    for isin, (mat, cpn) in BBK_LINKERS.items():
        if isin in BBK_PRICE_ONLY:
            m = pd.Timestamp(mat)
            px = _bbk(f"D.KCP.EUR.{BBK_PRICE_ONLY[isin]}.{isin}.A")
            px = px[px.index < m]
            cols[isin] = pd.Series([_real_ytm(p, d, m, cpn) for d, p in px.items()], index=px.index)
        else:
            cols[isin] = _bbk(f"D.REN.EUR.A630.{isin}.A")
    y = pd.DataFrame(cols).sort_index()
    mats = {i: pd.Timestamp(m) for i, (m, _) in BBK_LINKERS.items()}
    out = {}
    for d, row in y.iterrows():
        pts = sorted(((mats[i] - d).days / 365.25, v) for i, v in row.items() if pd.notna(v) and mats[i] > d)
        lo = [p for p in pts if p[0] <= 10]
        hi = [p for p in pts if p[0] > 10]
        if lo and hi:
            (t0, y0), (t1, y1) = lo[-1], hi[0]
            out[d] = y0 + (y1 - y0) * (10 - t0) / (t1 - t0)
    return pd.Series(out, dtype=float).sort_index()


def fetch_bbklinker(source_code: str, kind: str = "") -> pd.Series:
    """'real:10': interpolated 10-year real yield; 'bei:10': the Bundesbank's yield of the current 10-year Bund
    (BBSSY WT1010) minus that real yield. German linkers are indexed to euro-area HICP excluding tobacco."""
    real = _bbk_real10()
    if source_code == "real:10":
        s = real
    elif source_code == "bei:10":
        s = (_bbk("D.REN.EUR.A630.000000WT1010.A") - real).dropna()
    else:
        raise NoData(f"bbklinker: unknown series {source_code}")
    if s.empty:
        raise NoData(f"bbklinker {source_code}: no observations")
    return s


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
    freq = str(df["FREQUENCY"].iat[0]).upper() if "FREQUENCY" in df and len(df) else ""
    d = df["SURVEY_DATES"].astype(str)
    if freq.startswith("QUARTER"):  # YYYYQQ (202604 = 2026Q4), dated at quarter end like the other lending surveys
        idx = pd.PeriodIndex([f"{x[:4]}Q{int(x[4:])}" for x in d], freq="Q").to_timestamp(how="end").normalize()
    elif freq.startswith("MONTH"):  # YYYYMM, dated at month end
        idx = pd.PeriodIndex(pd.to_datetime(d, format="%Y%m"), freq="M").to_timestamp(how="end").normalize()
    else:
        idx = pd.to_datetime(d, format="%Y%m%d", errors="coerce")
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


# The BIS debt securities statistics have no euro-area issuer aggregate: "<measure>.EA21" is the sum of the 21 members'
# own rows (each issue is counted once, by its issuer's residence), on the quarters where all 21 report (from 1997Q3).
EURO_AREA_21 = ("AT", "BE", "BG", "HR", "CY", "EE", "FI", "FR", "DE", "GR", "IE", "IT", "LV", "LT", "LU", "MT", "NL",
                "PT", "SK", "SI", "ES")


def fetch_bisflows(source_code: str, kind: str = "") -> pd.Series:
    if source_code.endswith(".EA21"):
        stem = source_code[: -len("EA21")]
        parts = [fetch_bisflows(stem + c) for c in EURO_AREA_21]
        return pd.concat(parts, axis=1, join="inner").sum(axis=1)
    df = _bis_flows()
    df = df[df["KEY"] == source_code]
    if df.empty:
        raise NoData(f"BIS flows: no series {source_code}")
    idx = pd.PeriodIndex(df["TIME_PERIOD"].str.replace("-Q", "Q"), freq="Q").to_timestamp(how="end").normalize()
    return pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").to_numpy(), index=idx).dropna().sort_index()


# ---- EU KLEMS growth accounts (extract written by `bulk euklems`) ----

@lru_cache(maxsize=None)
def _euklems() -> pd.DataFrame:
    path = paths.RAW / "euklems" / "aggregates.parquet"
    if not path.exists():
        raise NoData("EU KLEMS extract missing: run `python -m country_data bulk euklems`")
    return pd.read_parquet(path)


def fetch_euklems(source_code: str, kind: str = "") -> pd.Series:
    geo, industry, var = source_code.split(":")
    df = _euklems()
    df = df[(df["geo"] == geo) & (df["industry"] == industry)]
    parts = [df[df["var"] == v].set_index("year")["value"].astype(float) for v in var.split("/")]
    s = parts[0] if len(parts) == 1 else (parts[0] / parts[1] * 100).dropna()
    if s.empty:
        raise NoData(f"EU KLEMS {source_code}: no values")
    s.index = pd.to_datetime(s.index.astype(int).astype(str) + "-12-31")
    return s.sort_index()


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
