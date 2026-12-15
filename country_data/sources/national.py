"""National and research sources, all keyless (probed 2026-12-02).

source_code formats:
  mof_jp     "10Y"                         Japan MoF JGB benchmark yields, daily from 1974 (columns 1Y..40Y)
  boc        "BD.CDN.10YR.DQ.YLD"          Bank of Canada Valet series id, daily
  bcb        "432"                         Banco Central do Brasil SGS series id (432 = Selic target), daily
  epu        "US"                          Economic Policy Uncertainty index column (All_Country_Data.xlsx), monthly
  pinksheet  "Crude oil, Brent"            World Bank Pink Sheet monthly price column (prefix match), monthly
  cbn        "ASI"                         Central Bank of Nigeria Statistical Bulletin table (NGX All-Share), monthly
"""
from __future__ import annotations

import io
import os
import re
import time
from datetime import date
from functools import lru_cache

from pathlib import Path

import pandas as pd
import requests

from .yahoo import NoData

HEADERS = {"User-Agent": "Mozilla/5.0 (country-data-research-pipeline/0.1)"}
LICENCES = {
    "mof_jp": "Japan Ministry of Finance: government open data, attribution (verify terms before publishing)",
    "boc": "Bank of Canada: free use with attribution (bankofcanada.ca/terms)",
    "bcb": "Banco Central do Brasil: open data (dadosabertos.bcb.gov.br)",
    "epu": "Economic Policy Uncertainty (Baker, Bloom and Davis): free with citation (policyuncertainty.com)",
    "pinksheet": "World Bank Commodity Price Data (Pink Sheet): CC BY 4.0",
}
PINK_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
PINK_FALLBACK = ("https://thedocs.worldbank.org/en/doc/18675f1d1639c7a34d463f59263ba0a2-0050012025/related/"
                 "CMO-Historical-Data-Monthly.xlsx")


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers=HEADERS, timeout=120, **kw)
    r.raise_for_status()
    return r


def _month_end(periods) -> pd.DatetimeIndex:
    return pd.PeriodIndex(list(periods), freq="M").to_timestamp(how="end").normalize()


@lru_cache(maxsize=None)
def _mof_table() -> pd.DataFrame:
    """jgbcme_all.csv holds the history to the end of last month; jgbcme.csv holds the current month."""
    base = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate"
    parts = []
    for url in (f"{base}/historical/jgbcme_all.csv", f"{base}/jgbcme.csv"):
        try:
            df = pd.read_csv(io.StringIO(_get(url).text), skiprows=1, na_values=["-"])
        except requests.RequestException:
            if parts:  # the current-month file is optional: keep the history
                continue
            raise
        df.index = pd.to_datetime(df.pop("Date"), format="%Y/%m/%d", errors="coerce")  # the file ends with a note
        parts.append(df[df.index.notna()])
    df = pd.concat(parts).sort_index()
    return df[~df.index.duplicated(keep="last")]


def fetch_mof_jp(source_code: str, kind: str = "") -> pd.Series:
    df = _mof_table()
    if source_code not in df:
        raise NoData(f"MoF column {source_code} not found")
    return pd.to_numeric(df[source_code], errors="coerce").dropna()


def fetch_boc(source_code: str, kind: str = "") -> pd.Series:
    j = _get(f"https://www.bankofcanada.ca/valet/observations/{source_code}/json").json()
    obs = [(o["d"], o.get(source_code, {}).get("v")) for o in j.get("observations", [])]
    s = pd.Series({pd.Timestamp(d): float(v) for d, v in obs if v not in (None, "")})
    if s.empty:
        raise NoData(f"Bank of Canada {source_code}: no observations")
    return s


def fetch_bcb(source_code: str, kind: str = "", start_year: int = 1986) -> pd.Series:
    """Daily SGS series are served in windows of at most 10 years, so fetch in 10-year chunks."""
    parts, today = [], date.today()
    for y in range(start_year, today.year + 1, 10):
        a, b = date(y, 1, 1), min(date(y + 9, 12, 31), today)
        url = (f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{source_code}/dados?formato=json"
               f"&dataInicial={a:%d/%m/%Y}&dataFinal={b:%d/%m/%Y}")
        r = requests.get(url, headers=HEADERS, timeout=120)
        if r.status_code == 404:  # window before the series starts
            continue
        r.raise_for_status()
        parts += r.json()
        time.sleep(0.5)
    if not parts:
        raise NoData(f"BCB SGS {source_code}: no observations")
    s = pd.Series({pd.to_datetime(o["data"], format="%d/%m/%Y"): float(o["valor"]) for o in parts})
    return s.sort_index()


@lru_cache(maxsize=None)
def _epu_table() -> pd.DataFrame:
    raw = pd.read_excel(io.BytesIO(_get("https://www.policyuncertainty.com/media/All_Country_Data.xlsx").content))
    raw = raw[pd.to_numeric(raw["Year"], errors="coerce").notna() & raw["Month"].notna()]
    raw.index = _month_end(f"{int(y)}-{int(m):02d}" for y, m in zip(raw["Year"], raw["Month"]))
    return raw


def fetch_epu(source_code: str, kind: str = "") -> pd.Series:
    df = _epu_table()
    if source_code not in df:
        raise NoData(f"EPU column {source_code!r} not found")
    return pd.to_numeric(df[source_code], errors="coerce").dropna()


@lru_cache(maxsize=None)
def _pink_table() -> pd.DataFrame:
    url = PINK_FALLBACK
    try:  # the workbook link changes with each monthly release; take the current one from the page
        m = re.search(r'href="([^"]+CMO-Historical-Data-Monthly\.xlsx)"', _get(PINK_PAGE).text)
        if m:
            url = m.group(1) if m.group(1).startswith("http") else "https://www.worldbank.org" + m.group(1)
    except requests.RequestException:
        pass
    raw = pd.read_excel(io.BytesIO(_get(url).content), sheet_name="Monthly Prices", header=None)
    names = [str(x).strip() for x in raw.iloc[4]]
    body = raw.iloc[6:]
    body = body[body[0].astype(str).str.match(r"^\d{4}M\d{2}$")]
    df = body.iloc[:, 1:].replace("…", None).apply(pd.to_numeric, errors="coerce")
    df.columns = names[1:]
    df.index = _month_end(s.replace("M", "-") for s in body[0])
    df.attrs["url"] = url
    return df


def fetch_pinksheet(source_code: str, kind: str = "") -> pd.Series:
    df = _pink_table()
    cols = [c for c in df.columns if c.lower().startswith(source_code.lower())]
    if not cols:
        raise NoData(f"Pink Sheet column starting {source_code!r} not found")
    out = df[cols[0]].dropna()
    out.attrs["source_name"] = cols[0]
    return out


# ---------------------------------------------------------------- uncertainty indices (author-published files)

UNCERTAINTY_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "uncertainty"
UNCERTAINTY_LICENCE = ("Free with citation: Ahir, Bloom and Furceri, World Uncertainty Index (worlduncertaintyindex.com); "
                       "Caldara and Iacoviello, Geopolitical Risk and Trade Policy Uncertainty (matteoiacoviello.com)")


def _uncertainty_file(pattern: str) -> Path:
    files = sorted(UNCERTAINTY_DIR.glob(pattern))
    if not files:
        from ..bulkfetch import uncertainty
        uncertainty(UNCERTAINTY_DIR.parents[1])
        files = sorted(UNCERTAINTY_DIR.glob(pattern))
    if not files:
        raise NoData(f"no file matching {pattern} in {UNCERTAINTY_DIR}")
    return files[-1]  # versioned names (e.g. WUI_M_dataset_2026_10) sort by date


@lru_cache(maxsize=None)
def _uncertainty_sheet(kind: str) -> pd.DataFrame:
    """Wide table indexed by period end: wui_q (sheet T2, 143 countries, quarterly from the 1950s),
    wui_m (sheet T1, 71 countries, monthly from 2008), gpr (monthly, GPR and GPRC_<ISO3> from 1985), tpu (monthly)."""
    if kind == "wui_q":
        df = pd.read_excel(_uncertainty_file("wui__WUI_Data.xlsx"), sheet_name="T2")
        idx = pd.PeriodIndex(df["year"].astype(str).str.upper().str.replace("Q", "-Q"), freq="Q")
    elif kind == "wui_m":
        df = pd.read_excel(_uncertainty_file("wui__WUI_M_dataset_*.xlsx"), sheet_name="T1")
        idx = pd.PeriodIndex(pd.to_datetime(df["date"]), freq="M")
    elif kind == "gpr":
        df = pd.read_excel(_uncertainty_file("gpr__data_gpr_export.xls"))
        idx = pd.PeriodIndex(pd.to_datetime(df["month"]), freq="M")
    elif kind == "tpu":
        df = pd.read_excel(_uncertainty_file("tpu__tpu_web_latest.xlsx"), sheet_name="TPU_MONTHLY")
        idx = pd.PeriodIndex(pd.to_datetime(df["DATE"]), freq="M")
    else:
        raise ValueError(kind)
    df.index = idx.to_timestamp(how="end").normalize()
    return df


def fetch_uncertainty(source_code: str, kind: str = "") -> pd.Series:
    """source_code "<sheet>:<column>": "wui_q:IND", "wui_m:IND", "gpr:GPRC_IND", "gpr:GPR", "tpu:TPU"."""
    sheet, col = source_code.split(":", 1)
    df = _uncertainty_sheet(sheet)
    if col not in df:
        raise NoData(f"{col} not in {sheet}")
    return pd.to_numeric(df[col], errors="coerce").dropna()


# ---------------------------------------------------------------- Cboe volatility indices

CBOE_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "cboe"
CBOE_LICENCE = ("Cboe index history files (cdn-api.cboe.com): furnished for convenience without accuracy guarantee; "
                "personal research use, do not redistribute")


def fetch_cboe(source_code: str, kind: str = "") -> pd.Series:
    """source_code is the Cboe index name ("VIX"): the daily close (or the single value column)."""
    path = CBOE_DIR / f"{source_code}_History.csv"
    if not path.exists() or time.time() - path.stat().st_mtime > 20 * 3600:
        # nothing else refreshes these files (bulk cboe_vol only runs by hand): fetch this one, via a temp file, and
        # keep the stored copy if Cboe does not answer (completion then shows the lag)
        try:
            r = requests.get(f"https://cdn-api.cboe.com/api/global/us_indices/daily_prices/{source_code}_History.csv",
                             headers=HEADERS, timeout=120)
            r.raise_for_status()
            if not r.content.lstrip().upper().startswith(b"DATE"):
                raise ValueError(f"Cboe {source_code}: unexpected reply")
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
            tmp.write_bytes(r.content)
            tmp.replace(path)
        except (requests.RequestException, ValueError):
            pass
    if not path.exists():
        raise NoData(f"no Cboe file for {source_code}")
    df = pd.read_csv(path)
    col = "CLOSE" if "CLOSE" in df else [c for c in df.columns if c != "DATE"][0]
    s = pd.Series(pd.to_numeric(df[col], errors="coerce").to_numpy(),
                  index=pd.to_datetime(df["DATE"], format="%m/%d/%Y")).dropna()
    return s[s > 0]


# ---------------------------------------------------------------- Jorda-Schularick-Taylor Macrohistory Database

JST_PATH = Path(__file__).resolve().parents[2] / "data" / "raw" / "macro_history" / "JSTdatasetR6.xlsx"
JST_LICENCE = ("Jorda-Schularick-Taylor Macrohistory Database R6 (macrohistory.net): CC BY-NC-SA 4.0, "
               "non-commercial use with attribution")


@lru_cache(maxsize=None)
def _jst() -> pd.DataFrame:
    if not JST_PATH.exists():
        from ..bulkfetch import macro_history
        macro_history(JST_PATH.parents[2])
    return pd.read_excel(JST_PATH)


def fetch_jst(source_code: str, kind: str = "") -> pd.Series:
    """source_code "<ISO3>:<column>", or "<ISO3>:<num>/<den>" for a ratio (e.g. tloans/gdp). Annual, year end."""
    iso, col = source_code.split(":", 1)
    df = _jst()
    df = df[df["iso"] == iso]
    if "/" in col:
        a, b = col.split("/")
        v = pd.to_numeric(df[a], errors="coerce") / pd.to_numeric(df[b], errors="coerce") * 100
    else:
        v = pd.to_numeric(df[col], errors="coerce")
    s = pd.Series(v.to_numpy(), index=pd.to_datetime(df["year"].astype(int).astype(str) + "-12-31")).dropna()
    if s.empty:
        raise NoData(f"JST {source_code}: no values")
    return s


# ---------------------------------------------------------------- IMF PortWatch (ship tracking)

PORTWATCH_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "portwatch"
PORTWATCH_LICENCE = ("IMF PortWatch (IMF and University of Oxford, AIS-based estimates): IMF terms of use; research use "
                     "with attribution, check IMF terms before redistributing")


@lru_cache(maxsize=None)
def _portwatch(name: str) -> pd.DataFrame:
    import json as _json
    path = PORTWATCH_DIR / f"{name}.json"
    if not path.exists():
        raise NoData(f"no PortWatch file {path.name}: run `python -m country_data bulk portwatch`")
    df = pd.DataFrame(_json.loads(path.read_text()))
    if "date" in df:
        d = df["date"]
        df["date"] = pd.to_datetime(d, unit="ms") if pd.api.types.is_numeric_dtype(d) else pd.to_datetime(d)
    return df


def fetch_portwatch(source_code: str, kind: str = "") -> pd.Series:
    """"trade:<ISO3>:<field>" (country daily port calls, import or export tonnes) or "choke:<name>:<field>"."""
    what, key, field = source_code.split(":", 2)
    df = _portwatch(f"trade_country_{key}") if what == "trade" else _portwatch("Daily_Chokepoints_Data")
    if what == "choke":
        df = df[df["portname"] == key]
    s = pd.Series(pd.to_numeric(df[field], errors="coerce").to_numpy(), index=pd.DatetimeIndex(df["date"]).normalize())
    s = s.dropna().groupby(level=0).last()
    if s.empty:
        raise NoData(f"PortWatch {source_code}: no values")
    return s


CBN_LICENCE = ("Central Bank of Nigeria Statistical Bulletin (cbn.gov.ng): public statistics republished from the Nigerian "
               "Exchange; attribution, check terms before redistributing")
CBN_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "cbn"
CBN_SITE = "https://www.cbn.gov.ng"
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def _opens_as_xlsx(path: Path) -> bool:
    import openpyxl
    try:
        openpyxl.load_workbook(path, read_only=True).close()
        return True
    except Exception:  # noqa: BLE001  an HTML page, a truncated body or an .xls file
        return False


def _cbn_financial_workbooks() -> list[Path]:
    """Stored Annual Statistical Bulletin financial statistics workbooks (about 4 MB each), newest edition first, after
    downloading the newest edition if it is not stored yet. The edition list is the JSON the bulletin page itself
    loads (probed 2026-12-09). A download is kept only if it opens as a workbook; if the list or the download
    fails, the stored editions are used."""
    from urllib.parse import quote
    CBN_DIR.mkdir(parents=True, exist_ok=True)
    try:
        items = _get(f"{CBN_SITE}/api/GetAnnualStatBulletin?format=json").json()
        editions = sorted(((int(m.group(1)), it["link"]) for it in items
                           if (m := re.match(r"(\d{4}) Statistical Bulletin: Financial", it.get("title") or ""))),
                          reverse=True)
        if editions:
            year, link = editions[0]
            path = CBN_DIR / f"{year}_financial{Path(link).suffix.lower()}"
            if not path.exists():
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(_get(CBN_SITE + quote(link)).content)
                if _opens_as_xlsx(tmp):
                    tmp.replace(path)
                else:
                    tmp.unlink()
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        pass  # the list changed shape or the site is down: use what is stored
    stored = sorted(CBN_DIR.glob("*_financial.xlsx"), reverse=True)
    if not stored:
        raise NoData("CBN Statistical Bulletin: edition list unavailable and no workbook stored")
    return stored


@lru_cache(maxsize=None)
def _cbn_monthly_table(title: str) -> pd.Series:
    """Year-by-month table whose sheet title contains `title` (e.g. Table A.19, All Share Index), as a month-end series,
    from the newest stored edition that has it."""
    err = None
    for path in _cbn_financial_workbooks():
        try:
            return _cbn_table(path, title)
        except Exception as e:  # noqa: BLE001  unreadable workbook or no such table: try the previous edition
            err = e
    raise NoData(f"CBN bulletin {title!r}: {err}")


def _cbn_table(path: Path, title: str) -> pd.Series:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = next((w for w in wb.worksheets
                   if any(isinstance(c, str) and title.lower() in c.lower()
                          for r in w.iter_rows(max_row=3, values_only=True) for c in r)), None)
        if ws is None:
            raise NoData(f"CBN bulletin: no sheet titled {title!r}")
        cols, out = None, {}
        for r in ws.iter_rows(values_only=True):
            if cols is None:  # header row: Year | January ... December
                names = [str(c).strip().lower()[:3] if c is not None else "" for c in r]
                if "jan" in names and "dec" in names:
                    cols = {i: MONTHS.index(n) + 1 for i, n in enumerate(names) if n in MONTHS}
                continue
            first = next((c for c in r if c not in (None, "")), None)
            try:
                year = int(float(str(first).strip().rstrip("*")))
            except ValueError:
                continue
            if not 1900 < year < 2100:
                continue
            for i, month in cols.items():
                v = r[i] if i < len(r) else None
                if isinstance(v, (int, float)) and v > 0:
                    out[f"{year}-{month:02d}"] = float(v)
    finally:
        wb.close()
    if not out:
        raise NoData(f"CBN bulletin {title!r}: no values")
    s = pd.Series(out).sort_index()
    s.index = _month_end(s.index)
    return s


def fetch_cbn(source_code: str, kind: str = "") -> pd.Series:
    """"ASI": Nigerian Exchange All-Share Index, end of month from January 1985 (bulletin table A.19)."""
    if source_code != "ASI":
        raise NoData(f"unknown CBN series {source_code}")
    return _cbn_monthly_table("All Share Index")
