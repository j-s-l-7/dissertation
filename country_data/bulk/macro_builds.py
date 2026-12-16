"""Macro-investing database builds (Track C of docs/DATASET_PLAN.md) that need a whole bulk file or many requests:
run as `python -m country_data bulk <job>`; the catalogue fetchers then read the small files these write.

  bis_flows   BIS locational banking statistics (all reporting countries' cross-border claims on and liabilities to
              each country's residents; stocks and FX/break-adjusted flows) and international debt securities by
              issuer residence (outstanding, net issues): one chunked pass over the stored bulk zips ->
              data/raw/bis/flows.parquet (KEY, TIME_PERIOD, OBS_VALUE; USD millions)
  cot         CFTC Commitments of Traders, futures only: legacy (1986-), traders in financial futures (2006-) and
              disaggregated (2006-) reports -> data/curated/positioning/cot_<report>.parquet, plus the check that
              longs equal shorts (open interest) for every market-week -> positioning/checks.json
  vintages    point-in-time data: Philadelphia Fed Real-Time Data Set (US GDP, prices, consumption, unemployment,
              payrolls, CPI, industrial production, M2: every vintage since 1965) and the OECD short-term statistics
              revisions database (monthly editions of CPI, production, retail, employment, GDP, CLI ... for each
              economy) -> data/curated/vintages/rtdsm_<VAR>.parquet, oecd_<ISO3>.parquet (vintage, period, value)
  breadth     market breadth from the stored company characteristics (data/curated/equity/characteristics/<ISO3>):
              each month, the share of a market's stocks with a positive 1-month return, a positive 12-1 month
              momentum, and a price within 5% of the 52-week high; euro area = the member markets pooled
              -> data/curated/equity/breadth.parquet
"""
from __future__ import annotations

import json
import os
import re
import time
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd


def _write(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
    df.to_parquet(tmp, index=False)
    tmp.replace(path)


def _scan(path: Path, want: dict[str, set[str]], key_cols: list[str], log, label: str) -> pd.DataFrame:
    """Rows of a BIS flat CSV whose dimension codes (the part before ': ') are in `want`; KEY joins key_cols' codes."""
    out, n = [], 0
    with zipfile.ZipFile(path) as z, z.open(z.namelist()[0]) as fh:
        head = pd.read_csv(z.open(z.namelist()[0]), nrows=0).columns
        col = {c.split(":")[0]: c for c in head}
        use = sorted({*want, *key_cols, "TIME_PERIOD", "OBS_VALUE"})
        for ch in pd.read_csv(fh, usecols=[col[c] for c in use], chunksize=2_000_000, dtype=str):
            n += len(ch)
            ch.columns = [c.split(":")[0] for c in ch.columns]
            sel = ch["OBS_VALUE"].notna()
            for c, ok in want.items():
                sel &= ch[c].str.split(":").str[0].isin(ok)
            if sel.any():
                x = ch[sel]
                key = pd.Series(label, index=x.index)
                for c in key_cols:
                    key = key + "." + x[c].str.split(":").str[0]
                out.append(pd.DataFrame({"KEY": key, "TIME_PERIOD": x["TIME_PERIOD"], "OBS_VALUE": x["OBS_VALUE"]}))
            if n % 20_000_000 < 2_000_000:
                log(f"  {label}: {n:,} rows read")
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["KEY", "TIME_PERIOD", "OBS_VALUE"])


def bis_flows(root: Path, log=print) -> int:
    d = Path(root) / "raw" / "bis"
    out = d / "flows.parquet"
    srcs = [d / "WS_LBS_D_PUB_csv_flat.zip", d / "WS_DEBT_SEC2_PUB_csv_flat.zip"]
    if out.exists() and all(out.stat().st_mtime > s.stat().st_mtime for s in srcs if s.exists()):
        log("BIS flows: extract is newer than the bulk files; skipped")  # the BIS updates these quarterly
        return 0
    lbs = _scan(d / "WS_LBS_D_PUB_csv_flat.zip",
                {"FREQ": {"Q"}, "L_MEASURE": {"S", "F"}, "L_POSITION": {"C", "L"}, "L_INSTR": {"A"}, "L_DENOM": {"TO1"},
                 "L_CURR_TYPE": {"A"}, "L_PARENT_CTY": {"5J"}, "L_REP_BANK_TYPE": {"A"}, "L_REP_CTY": {"5A"},
                 "L_CP_SECTOR": {"A"}, "L_POS_TYPE": {"N"}},
                ["L_MEASURE", "L_POSITION", "L_CP_COUNTRY"], log, "LBS")
    ids = _scan(d / "WS_DEBT_SEC2_PUB_csv_flat.zip",
                {"FREQ": {"Q"}, "ISSUER_NAT": {"3P"}, "ISSUER_BUS_IMM": {"1"}, "ISSUER_BUS_ULT": {"1"}, "MARKET": {"C"},
                 "ISSUE_TYPE": {"A"}, "ISSUE_CUR_GROUP": {"A"}, "ISSUE_CUR": {"TO1"}, "ISSUE_OR_MAT": {"A"},
                 "ISSUE_RE_MAT": {"A"}, "ISSUE_RATE": {"A"}, "ISSUE_RISK": {"A"}, "ISSUE_COL": {"A"}, "MEASURE": {"I", "G"}},
                ["MEASURE", "ISSUER_RES"], log, "IDS")
    df = pd.concat([lbs, ids], ignore_index=True).drop_duplicates(["KEY", "TIME_PERIOD"], keep="last")
    _write(df, out)
    log(f"BIS flows: {df['KEY'].nunique():,} series, {len(df):,} observations")
    return int(df["KEY"].nunique())


CFTC = "https://www.cftc.gov/files/dea/history"
COT_FILES = {  # report -> (history zip, yearly zip pattern from 2017)
    "legacy": ("deacot1986_2016.zip", "deacot{y}.zip"),
    "tff": ("fin_fut_txt_2006_2016.zip", "fut_fin_txt_{y}.zip"),
    "disagg": ("fut_disagg_txt_hist_2006_2016.zip", "fut_disagg_txt_{y}.zip"),
}
COT_GROUPS = {  # report -> trader groups whose long + short (+ spread) positions sum to open interest
    "legacy": ["noncommercial", "commercial", "nonreportable"],
    "tff": ["dealer", "asset_mgr", "lev_money", "other_rept", "nonrept"],
    "disagg": ["prod_merc", "swap", "m_money", "other_rept", "nonrept"],
}


def _norm(c: str) -> str:
    c = re.sub(r"[^a-z0-9]+", "_", c.strip().lower().replace("(all)", "all")).strip("_")
    return re.sub(r"_+", "_", c)


def _cot_download(d: Path, name: str, refresh: bool, log) -> Path | None:
    import requests
    path = d / name
    if path.exists() and not refresh:
        return path
    r = requests.get(f"{CFTC}/{name}", headers={"User-Agent": "country-data-research-pipeline/0.1"}, timeout=300)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    if r.content[:2] != b"PK":
        raise ValueError(f"CFTC {name}: not a zip ({r.content[:60]!r})")
    tmp = path.with_name(f"{name}.{os.getpid()}.part")
    tmp.write_bytes(r.content)
    tmp.replace(path)
    log(f"  {name}: {len(r.content) / 1e6:.1f} MB")
    time.sleep(1.0)
    return path


def cot(root: Path, log=print) -> int:
    d = Path(root) / "raw" / "cftc"
    d.mkdir(parents=True, exist_ok=True)
    out_dir = Path(root) / "curated" / "positioning"
    this = date.today().year
    checks, n = {}, 0
    for report, (hist, yearly) in COT_FILES.items():
        zips = [_cot_download(d, hist, False, log)]
        for y in range(2017, this + 1):
            zips.append(_cot_download(d, yearly.format(y=y), y >= this - 1, log))
        parts = []
        for zp in [z for z in zips if z is not None]:
            with zipfile.ZipFile(zp) as z:
                for member in z.namelist():
                    df = pd.read_csv(z.open(member), dtype=str, low_memory=False)
                    df.columns = [_norm(c) for c in df.columns]
                    parts.append(df)
        df = pd.concat(parts, ignore_index=True)
        datec = next(c for c in df.columns if c.endswith("yyyy_mm_dd"))
        keep = [c for c in df.columns if c == "open_interest_all" or
                (c.endswith("_all") and "_positions_" in c and not c.startswith(("change_", "pct_", "traders_")))]
        tab = df[["market_and_exchange_names", "cftc_contract_market_code"] + keep].copy()
        tab.insert(0, "date", pd.to_datetime(df[datec], errors="coerce"))
        tab = tab.rename(columns={"market_and_exchange_names": "market", "cftc_contract_market_code": "code"})
        tab["code"] = tab["code"].str.strip()
        for c in keep:
            tab[c] = pd.to_numeric(tab[c].str.replace(",", "").str.strip(), errors="coerce")
        tab = tab.dropna(subset=["date"]).drop_duplicates(["code", "date"], keep="last").sort_values(["code", "date"])
        _write(tab, out_dir / f"cot_{report}.parquet")
        # every trader's long (or short) position, plus spreads on both sides, adds up to open interest
        longs = sum(tab.get(f"{g}_positions_long_all", 0) for g in COT_GROUPS[report])
        shorts = sum(tab.get(f"{g}_positions_short_all", 0) for g in COT_GROUPS[report])
        spread = sum(tab.get(f"{g}_positions_spread_all", tab.get(f"{g}_positions_spreading_all", 0))
                     for g in COT_GROUPS[report])
        ok_l = ((longs + spread - tab["open_interest_all"]).abs() <= 2)
        ok_s = ((shorts + spread - tab["open_interest_all"]).abs() <= 2)
        checks[report] = {"market_weeks": int(len(tab)), "markets": int(tab["code"].nunique()),
                          "first": str(tab["date"].min().date()), "last": str(tab["date"].max().date()),
                          "longs_equal_oi": round(float(ok_l.mean()), 5), "shorts_equal_oi": round(float(ok_s.mean()), 5)}
        log(f"COT {report}: {checks[report]}")
        n += len(tab)
    (out_dir / "checks.json").write_text(json.dumps(checks, indent=1))
    return n


RTDSM = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/real-time-data/data-files/xlsx/"
         "{f}.xlsx")
# cpiMvMd, m2MvMd (not read as Excel) and employMvMd (a date column openpyxl rejects) failed on 2026-12-11/12: left out
RTDSM_FILES = ["routputQvQd", "noutputQvQd", "pQvQd", "rconQvQd", "rucQvMd", "iptMvMd"]
OECD_REV = "https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES_REVISIONS@DF_STES_REVISIONS,4.0/{area}.........?format=csvfile"
OECD_REV_AREAS = {"USA": "USA", "EMU": "EA20", "GBR": "GBR", "JPN": "JPN", "CAN": "CAN", "CHN": "CHN", "IND": "IND",
                  "DEU": "DEU", "FRA": "FRA", "ITA": "ITA", "ESP": "ESP", "KOR": "KOR", "AUS": "AUS", "MEX": "MEX",
                  "BRA": "BRA", "IDN": "IDN", "ZAF": "ZAF", "TUR": "TUR", "CHE": "CHE", "SWE": "SWE", "NLD": "NLD"}


def _vintage_label(col: str) -> str | None:
    """RTDSM column names end in the vintage: ROUTPUT65Q4 (quarterly) or EMPLOY65M11 (monthly) -> '1965Q4', '1965-11'."""
    m = re.search(r"(\d{2})([QM])(\d{1,2})$", col)
    if not m:
        return None
    yy, kind, n = int(m.group(1)), m.group(2), int(m.group(3))
    year = 1900 + yy if yy >= 60 else 2000 + yy
    return f"{year}Q{n}" if kind == "Q" else f"{year}-{n:02d}"


def vintages(root: Path, log=print) -> int:
    import io
    import requests
    h = {"User-Agent": "country-data-research-pipeline/0.1"}
    out_dir = Path(root) / "curated" / "vintages"
    n = 0
    # editions are monthly and the Sunday block runs weekly: refetch a file only when it is over 25 days old
    fresh = lambda path: path.exists() and time.time() - path.stat().st_mtime < 25 * 86400  # noqa: E731
    for f in RTDSM_FILES:
        if fresh(out_dir / f"rtdsm_{re.sub(r'(QvQd|QvMd|MvMd)$', '', f).upper()}.parquet"):
            continue
        try:
            r = requests.get(RTDSM.format(f=f), headers=h, timeout=300)
            r.raise_for_status()
            raw = pd.read_excel(io.BytesIO(r.content), dtype=object)
        except Exception as e:  # noqa: BLE001
            log(f"  RTDSM {f}: {type(e).__name__} {str(e)[:100]}")
            continue
        date_col = raw.columns[0]
        long = raw.melt(id_vars=date_col, var_name="col", value_name="value")
        long["vintage"] = long["col"].map(_vintage_label)
        long["value"] = pd.to_numeric(long["value"], errors="coerce")
        long = long.dropna(subset=["vintage", "value"]).rename(columns={date_col: "period"})
        long["period"] = long["period"].astype(str).str.replace(":", "")
        var = re.sub(r"(QvQd|QvMd|MvMd)$", "", f).upper()
        tab = long[["vintage", "period", "value"]].assign(variable=var, source="Philadelphia Fed RTDSM")
        _write(tab, out_dir / f"rtdsm_{var}.parquet")
        log(f"  RTDSM {var}: {tab['vintage'].nunique()} vintages, {len(tab):,} values")
        n += len(tab)
        time.sleep(1.0)
    for iso, area in OECD_REV_AREAS.items():
        if fresh(out_dir / f"oecd_{iso}.parquet"):
            continue
        try:
            r = requests.get(OECD_REV.format(area=area), headers=h, timeout=600)
            if r.status_code == 404:
                log(f"  OECD revisions {area}: none")
                continue
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text), dtype=str)
        except Exception as e:  # noqa: BLE001
            log(f"  OECD revisions {area}: {type(e).__name__} {str(e)[:100]}")
            time.sleep(60)
            continue
        tab = pd.DataFrame({"vintage": df["EDITION"], "period": df["TIME_PERIOD"],
                            "value": pd.to_numeric(df["OBS_VALUE"], errors="coerce"),
                            "variable": df["MEASURE"] + "." + df["UNIT_MEASURE"] + "." + df["ACTIVITY"] + "." + df["FREQ"],
                            "source": "OECD short-term economic statistics revisions"}).dropna(subset=["value"])
        _write(tab, out_dir / f"oecd_{iso}.parquet")
        log(f"  OECD revisions {iso} ({area}): {tab['vintage'].nunique()} editions, {tab['variable'].nunique()} "
            f"series, {len(tab):,} values")
        n += len(tab)
        time.sleep(90)  # the OECD allows 20-60 calls an hour
    return n


EURO_MEMBERS = ["AUT", "BEL", "CYP", "DEU", "ESP", "EST", "FIN", "FRA", "GRC", "HRV", "IRL", "ITA", "LTU", "LUX", "LVA",
                "MLT", "NLD", "PRT", "SVK", "SVN"]
MIN_STOCKS = 20


def _breadth_one(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("month")
    out = pd.DataFrame({
        "n": g["ret_1m"].count(),
        "up1m": g["ret_1m"].apply(lambda s: (s.dropna() > 0).mean()),
        "up12m": g["mom_12_1"].apply(lambda s: (s.dropna() > 0).mean() if s.notna().sum() >= MIN_STOCKS else float("nan")),
        "high52": g["high52"].apply(lambda s: (s.dropna() >= 0.95).mean() if s.notna().sum() >= MIN_STOCKS else float("nan")),
    })
    return out[out["n"] >= MIN_STOCKS].reset_index()


def breadth(root: Path, log=print) -> int:
    d = Path(root) / "curated" / "equity" / "characteristics"
    parts, euro = [], []
    for f in sorted(d.glob("*.parquet")):
        df = pd.read_parquet(f, columns=["symbol", "month", "ret_1m", "mom_12_1", "high52"])
        b = _breadth_one(df).assign(iso3=f.stem)
        parts.append(b)
        if f.stem in EURO_MEMBERS:
            euro.append(df)
    if euro:
        parts.append(_breadth_one(pd.concat(euro, ignore_index=True)).assign(iso3="EMU"))
    tab = pd.concat(parts, ignore_index=True)
    tab["month"] = pd.to_datetime(tab["month"]).dt.to_period("M").dt.to_timestamp(how="end").dt.normalize()
    _write(tab[["iso3", "month", "n", "up1m", "up12m", "high52"]], Path(root) / "curated" / "equity" / "breadth.parquet")
    log(f"breadth: {tab['iso3'].nunique()} markets, {len(tab):,} market-months")
    valuation(root, log)  # here so the Sunday block, which runs breadth after the company builds, refreshes it too
    return len(tab)


def valuation(root: Path, log=print) -> int:
    """Bottom-up aggregate earnings yields (country_data.equity.valuation)."""
    from country_data.equity import valuation as val
    return val.run(Path(root), log=log)


JOBS = {"bis_flows": bis_flows, "cot": cot, "vintages": vintages, "breadth": breadth, "valuation": valuation}
