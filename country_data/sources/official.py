"""Official, keyless statistical APIs. Each batch is fetched once per run and cached, because the OECD API
allows only about 20-60 calls an hour.

source_code formats:
  bis        "US"                         BIS WS_CBPOL central bank policy rate, monthly (end of month)
  oecd       "USA:IRLT"                   OECD DF_FINMARK monthly measure (IRLT 10Y yield, IR3TIB 3M interbank)
  ecb        "YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y"   any ECB Data Portal series key
  worldbank  "GBR:GOV_WGI_PV.EST"         World Bank indicator, annual (dated 31 Dec)
  bisxru     "D:IN" / "M:IN"              BIS WS_XRU national currency per USD: daily (D) or monthly average (M)
  imf        "FRA:CG_DEBT_GDP"            IMF DataMapper indicator, annual: Global Debt Database (CG_/GG_DEBT_GDP),
                                          WEO (GGXWDG_NGDP, GGXCNL_NGDP), Public Finances in Modern History (d, pb)
  bisbulk    "WS_DSR:Q.US.P"              one series of a BIS bulk file (data.bis.org/bulkdownload), keyed by the
                                          file's own dimension codes in column order (frequency first)
  imfsdmx    "CPI:.CPI._T.IX.M:IND.CPI._T.IX.M"   one series of an all-country IMF SDMX download (api.imf.org,
                                          keyless): dataflow, the download's key pattern (country left empty),
                                          the series key; the download is stored under data/raw/imf
  wbincome   "IND"                        World Bank historical income classification (OGHIST.xlsx), annual from 1987
"""
from __future__ import annotations

import io
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd
import requests

from country_data.sources.yahoo import NoData
from country_data.core import paths

HEADERS = {"User-Agent": "country-data-research-pipeline/0.1"}
LICENCES = {
    "bis": "BIS statistics: free use with the BIS cited as source (data.bis.org/help/legal)",
    "oecd": "OECD data: use subject to OECD terms (licence page returned 403; confirm before publishing)",
    "ecb": "ECB statistics: reuse allowed crediting the ECB, statistics unmodified (ECB usage policy)",
    "worldbank": "World Bank: CC BY 4.0 unless the dataset states otherwise",
    "wbincome": "World Bank: CC BY 4.0 unless the dataset states otherwise",
    "bisxru": "BIS statistics: free use with the BIS cited as source (data.bis.org/help/legal)",
    "bisbulk": "BIS statistics: free use with the BIS cited as source (data.bis.org/help/legal)",
    "imf": ("IMF data: free reuse with accurate attribution to the IMF; commercial reuse needs IMF permission "
            "(imf.org/en/About/copyright-and-terms, read 2026-12-02)"),
    "imfsdmx": ("IMF data: free reuse with accurate attribution to the IMF; commercial reuse needs IMF permission "
                "(imf.org/en/About/copyright-and-terms, read 2026-12-02)"),
}


def _get(url: str) -> requests.Response:
    r = requests.get(url, headers=HEADERS, timeout=120)
    r.raise_for_status()
    return r


def _to_dates(periods: pd.Series, freq: str) -> pd.DatetimeIndex:
    """'2026-10' -> 2026-10-31, '2025' -> 2025-12-31, '2026-11-30' unchanged. Period-end dating means a
    monthly average is stamped when it is complete, not at the start of the month it averages."""
    if freq == "D":
        return pd.DatetimeIndex(pd.to_datetime(periods))
    return pd.PeriodIndex(periods.astype(str), freq=freq).to_timestamp(how="end").normalize()


def _bis_query(url: str, flow: str, freq: str, collection: str = "") -> pd.DataFrame:
    """A BIS query; when the service does not answer, the same rows from the BIS's whole file, which the daily refresh
    keeps on disk. The service was down from 24 Dec 2026; on 28 Dec the two agreed to the last digit in all 91 rates."""
    try:
        return pd.read_csv(io.StringIO(_get(url).text))
    except requests.RequestException as e:
        print(f"BIS service: {type(e).__name__} {str(e)[:60]}; using the whole file {flow} instead", flush=True)
        df = _bis_bulk(flow)
        codes = df["KEY"].str.split(".", expand=True)
        keep = codes[0].eq(freq) & (codes[codes.shape[1] - 1].eq(collection) if collection else True)
        return df[keep].assign(REF_AREA=codes[1])


@lru_cache(maxsize=None)
def _bis_all() -> pd.DataFrame:
    return _bis_query("https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/M.?format=csv&detail=dataonly",
                      "WS_CBPOL", "M")


# BIS area codes for the currencies the INR conversion needs (XM = euro area; synthetic euro before 1999).
BIS_XRU_AREAS = ["IN", "GB", "XM", "CH", "JP", "HK", "CN", "TW", "AU", "KR", "CA", "BR", "MX", "ID", "SG", "SE",
                 "IL", "ZA", "SA", "AE", "VN",
                 # euro members: before 1999 these carry the legacy currency (DEM, FRF, ITL, NLG, IEP) converted
                 # to euro at the fixed rate, so their moves are the national currency's, not the synthetic euro's
                 "DE", "FR", "IT", "NL", "IE"]


@lru_cache(maxsize=None)
def _bis_xru(freq: str) -> pd.DataFrame:
    # Collection A = average of the period (the daily rate for D). Monthly A reaches back furthest
    # (GBP from 1791, ZAR from 1900; probed 2026-12-02).
    from country_data.core.universe import markets
    areas = BIS_XRU_AREAS + [m["iso2"] for m in markets() if m["iso2"] not in BIS_XRU_AREAS]
    url = (f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_XRU/1.0/{freq}.{'+'.join(areas)}..A"
           "?format=csv&detail=dataonly")
    return _bis_query(url, "WS_XRU", freq, "A")


@lru_cache(maxsize=None)
def _oecd_measure(measure: str) -> pd.DataFrame:
    # Empty REF_AREA = all areas; 6 trailing dots for the remaining dimensions (probed 2026-12-02).
    url = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/"
           f".M.{measure}......?format=csvfilewithlabels")
    return pd.read_csv(io.StringIO(_get(url).text))


@lru_cache(maxsize=None)
def _worldbank_indicator(indicator: str) -> pd.DataFrame:
    # 296 areas x 66 years is about 19,500 rows, near one page's 20,000: follow the pages so a new year never
    # silently drops the last rows
    rows, page, pages = [], 1, 1
    while page <= pages:
        url = f"https://api.worldbank.org/v2/country/all/indicator/{indicator}?format=json&per_page=20000&page={page}"
        j = _get(url).json()
        pages = int(j[0].get("pages", 1)) if j and isinstance(j[0], dict) else 1
        rows += [(o["countryiso3code"], o["date"], o["value"]) for o in (j[1] if len(j) > 1 and j[1] else [])
                 if o.get("value") is not None]
        page += 1
    return pd.DataFrame(rows, columns=["iso3", "year", "value"])


@lru_cache(maxsize=None)
def _imf_indicator(indicator: str) -> dict:
    # The IMF edge answers 403 to our custom User-Agent but serves the default requests client (probed 2026-12-02).
    r = requests.get(f"https://www.imf.org/external/datamapper/api/v1/{indicator}", timeout=120)
    r.raise_for_status()
    return r.json().get("values", {}).get(indicator, {})


def _series(df: pd.DataFrame, period_col: str, value_col: str, freq: str, what: str) -> pd.Series:
    if df.empty:
        raise NoData(f"no rows for {what}")
    s = pd.Series(pd.to_numeric(df[value_col], errors="coerce").to_numpy(), index=_to_dates(df[period_col], freq))
    return s.dropna()


BIS_BULK_DIR = paths.RAW / "bis"
BIS_META = {"STRUCTURE", "STRUCTURE_ID", "ACTION"}


@lru_cache(maxsize=None)
def _bis_bulk(flow: str) -> pd.DataFrame:
    """A whole BIS bulk file as KEY, TIME_PERIOD, OBS_VALUE. KEY joins the codes of the dimension columns that sit
    between ACTION and TIME_PERIOD ("Q: Quarterly" -> "Q"), in file order."""
    import zipfile
    path = BIS_BULK_DIR / f"{flow}_csv_flat.zip"
    if not path.exists():
        from country_data.equity.exchanges import download_resume
        download_resume(f"https://data.bis.org/static/bulk/{flow}_csv_flat.zip", path, HEADERS)
    with zipfile.ZipFile(path) as z:
        df = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)
    cols = list(df.columns)
    tp = next(c for c in cols if c.split(":")[0] == "TIME_PERIOD")
    dims = [c for c in cols[:cols.index(tp)] if c.split(":")[0] not in BIS_META]
    key = df[dims[0]].astype(str).str.split(":").str[0]
    for c in dims[1:]:
        key = key + "." + df[c].astype(str).str.split(":").str[0]
    val = next(c for c in cols if c.split(":")[0] == "OBS_VALUE")
    return pd.DataFrame({"KEY": key, "TIME_PERIOD": df[tp].astype(str), "OBS_VALUE": df[val]})


def fetch_bisbulk(source_code: str, kind: str = "") -> pd.Series:
    flow, key = source_code.split(":", 1)
    df = _bis_bulk(flow)
    freq = {"A": "Y"}.get(key[0], key[0])
    return _series(df[df["KEY"] == key], "TIME_PERIOD", "OBS_VALUE", freq, f"BIS {source_code}")


def fetch_bis(source_code: str, kind: str = "") -> pd.Series:
    df = _bis_all()
    return _series(df[df["REF_AREA"] == source_code], "TIME_PERIOD", "OBS_VALUE", "M", f"BIS {source_code}")


def fetch_bisxru(source_code: str, kind: str = "") -> pd.Series:
    freq, area = source_code.split(":")
    df = _bis_xru(freq)
    return _series(df[df["REF_AREA"] == area], "TIME_PERIOD", "OBS_VALUE", freq, f"BIS XRU {source_code}")


def fetch_oecd(source_code: str, kind: str = "") -> pd.Series:
    area, measure = source_code.split(":")
    df = _oecd_measure(measure)
    s = _series(df[df["REF_AREA"] == area], "TIME_PERIOD", "OBS_VALUE", "M", f"OECD {source_code}")
    if kind == "price_index":  # a price index is never 0: OECD's zeros are placeholders (CHL 2026-09..11, SVN 1994)
        s = s[s > 0]           # or values rounded away at the 2015 base (BRA before 1988-10, about 1e-8)
    return s


def fetch_ecb(source_code: str, kind: str = "") -> pd.Series:
    flow, key = source_code.split("/", 1)
    r = _get(f"https://data-api.ecb.europa.eu/service/data/{flow}/{key}?format=csvdata")
    df = pd.read_csv(io.StringIO(r.text))
    freq = "D" if key.startswith(("B.", "D.")) else "Q" if key.startswith("Q.") else "M"
    return _series(df, "TIME_PERIOD", "OBS_VALUE", freq, f"ECB {source_code}")


@lru_cache(maxsize=None)
def _worldbank_country(iso3: str, indicator: str) -> pd.DataFrame:
    url = f"https://api.worldbank.org/v2/country/{iso3}/indicator/{indicator}?format=json&per_page=20000"
    j = _get(url).json()
    rows = [(o["countryiso3code"] or iso3, o["date"], o["value"]) for o in (j[1] if len(j) > 1 and j[1] else [])
            if o.get("value") is not None]
    return pd.DataFrame(rows, columns=["iso3", "year", "value"])


def fetch_worldbank(source_code: str, kind: str = "") -> pd.Series:
    iso3, indicator = source_code.split(":")
    df = _worldbank_indicator(indicator)
    df = df[df["iso3"] == iso3]
    if len(df) <= 1:
        # For indicators shared by several World Bank databases (e.g. SIPRI military spending), the all-countries
        # call answers with only each country's latest value; the single-country call has the full history.
        one = _worldbank_country(iso3, indicator)
        if len(one) > len(df):
            df = one
    return _series(df, "year", "value", "Y", f"World Bank {source_code}")


def fetch_imf(source_code: str, kind: str = "", today: date | None = None) -> pd.Series:
    """WEO and Fiscal Monitor carry projections five years ahead, so only years before the current one are kept.
    The last one or two kept years can still be IMF staff estimates that later vintages revise."""
    iso3, indicator = source_code.split(":")
    year = (today or date.today()).year
    vals = _imf_indicator(indicator).get(iso3, {})
    df = pd.DataFrame([(y, v) for y, v in vals.items() if int(y) < year], columns=["year", "value"])
    return _series(df, "year", "value", "Y", f"IMF {source_code}")


IMF_DIR = paths.RAW / "imf"
IMF_DATA = "https://api.imf.org/external/sdmx/2.1/data/IMF.STA,{flow}/{pattern}?startPeriod=1800&detail=dataonly"


def imf_path(flow: str, pattern: str) -> Path:
    return IMF_DIR / f"{flow}__{pattern}.csv.gz"


def download_imf(flow: str, pattern: str) -> Path:
    """One all-country IMF SDMX download (CSV, observations only), stored gzipped; replaces the stored file only once
    the new one is complete."""
    import gzip
    path = imf_path(flow, pattern)
    path.parent.mkdir(parents=True, exist_ok=True)
    r = requests.get(IMF_DATA.format(flow=flow, pattern=pattern), timeout=600,
                     headers={**HEADERS, "Accept": "application/vnd.sdmx.data+csv;version=1.0.0"})
    r.raise_for_status()
    if not r.content.startswith(b"DATAFLOW"):
        raise ValueError(f"IMF {flow} {pattern}: not an SDMX CSV ({r.content[:80]!r})")
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(r.content))
    tmp.replace(path)
    return path


@lru_cache(maxsize=None)
def _imf_bulk(flow: str, pattern: str) -> pd.DataFrame:
    """A stored IMF download as KEY (its dimension codes, country first), TIME_PERIOD, OBS_VALUE."""
    path = imf_path(flow, pattern)
    if not path.exists():
        download_imf(flow, pattern)
    head = pd.read_csv(path, nrows=0).columns.tolist()
    dims = head[1:head.index("TIME_PERIOD")]
    df = pd.read_csv(path, usecols=dims + ["TIME_PERIOD", "OBS_VALUE"], dtype=str, keep_default_na=False)
    key = df[dims[0]]
    for c in dims[1:]:
        key = key + "." + df[c]
    return pd.DataFrame({"KEY": key, "TIME_PERIOD": df["TIME_PERIOD"], "OBS_VALUE": df["OBS_VALUE"]})


def _imf_dates(periods: pd.Series) -> pd.DatetimeIndex:
    """'2026-M10' -> 2026-10-31, '2026-Q1' -> 2026-03-31, '2025' -> 2025-12-31 (period end)."""
    p = periods.astype(str)
    if p.str.contains("-M").all():
        return pd.PeriodIndex(p.str.replace("-M", "-"), freq="M").to_timestamp(how="end").normalize()
    if p.str.contains("-Q").all():
        return pd.PeriodIndex(p.str.replace("-Q", "Q"), freq="Q").to_timestamp(how="end").normalize()
    return pd.PeriodIndex(p, freq="Y").to_timestamp(how="end").normalize()


def fetch_imfsdmx(source_code: str, kind: str = "") -> pd.Series:
    flow, pattern, key = source_code.split(":")
    df = _imf_bulk(flow, pattern)
    df = df[(df["KEY"] == key) & (df["OBS_VALUE"] != "")]
    if df.empty:
        raise NoData(f"no rows for IMF {flow} {key}")
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").to_numpy(), index=_imf_dates(df["TIME_PERIOD"]))
    return s.dropna().sort_index()


WB_INCOME_URL = "https://datacatalogfiles.worldbank.org/ddh-published/0037712/DR0090754/OGHIST.xlsx"
WB_INCOME_PATH = paths.RAW / "worldbank" / "OGHIST.xlsx"
INCOME_GROUP = {"L": 1, "LM": 2, "UM": 3, "H": 4}


@lru_cache(maxsize=None)
def _wb_income_table() -> dict[str, dict[int, int]]:
    """World Bank historical income classifications (OGHIST.xlsx, sheet 'Country Analytical History'): one row per
    economy, one column per GNI data year from 1987 (classification published each 1 July for the previous year).
    Refetched when the stored file is over 30 days old; the stored file is used if the download fails."""
    import time
    import openpyxl
    p = WB_INCOME_PATH
    if not p.exists() or time.time() - p.stat().st_mtime > 30 * 86400:
        try:
            r = requests.get(WB_INCOME_URL, headers=HEADERS, timeout=120)
            r.raise_for_status()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(r.content)
            try:  # keep the reply only if it is the workbook (not an error page answered 200)
                wb = openpyxl.load_workbook(tmp, read_only=True)
                ok = "Country Analytical History" in wb.sheetnames
                wb.close()
            except Exception:  # noqa: BLE001
                ok = False
            if not ok:
                tmp.unlink()
                raise requests.RequestException("OGHIST reply is not the workbook")
            tmp.replace(p)
        except requests.RequestException:
            if not p.exists():
                raise
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    try:
        years, out = None, {}
        for r in wb["Country Analytical History"].iter_rows(values_only=True):
            if years is None:
                if isinstance(r[1], str) and r[1].strip().lower().startswith("data for calendar year"):
                    years = {i: int(v) for i, v in enumerate(r) if isinstance(v, (int, float)) and 1900 < v < 2100}
                continue
            code = r[0]
            if isinstance(code, str) and len(code.strip()) == 3 and code.strip().isalpha():
                vals = {y: INCOME_GROUP[str(r[i]).strip().rstrip("*")] for i, y in years.items()
                        if i < len(r) and str(r[i]).strip().rstrip("*") in INCOME_GROUP}
                if vals:
                    out[code.strip().upper()] = vals
    finally:
        wb.close()
    return out


def fetch_wbincome(source_code: str, kind: str = "") -> pd.Series:
    """"IND": World Bank income group by GNI data year (1 low, 2 lower middle, 3 upper middle, 4 high), dated 31 Dec."""
    vals = _wb_income_table().get(source_code)
    if not vals:
        raise NoData(f"no World Bank income classification for {source_code}")
    df = pd.DataFrame(sorted(vals.items()), columns=["year", "value"])
    return _series(df, "year", "value", "Y", f"World Bank income classification {source_code}")
