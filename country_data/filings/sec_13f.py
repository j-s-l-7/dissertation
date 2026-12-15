"""Institutional ownership from SEC Form 13F data sets (2013Q2 onward; raw zips from `bulk sec_13f`).

  python -m country_data exchange sec-13f          parse -> aggregate -> map CUSIPs -> per-stock quarterly table

Rules (point in time):
  - original 13F-HR filings only (amendments are skipped), filed within 47 days of the quarter end (the 45-day
    deadline plus a weekend), so every quarter's figures were public by `known_from` = quarter end + 47 days
  - common-share positions only (SSHPRNAMTTYPE "SH"), no put/call rows
  - VALUE is in thousand USD before 2023-01-03 and in USD from then on (SEC change); rows reported in the other unit
    (implied price more than 300x the median holder's) are corrected; stored as USD
Per security and quarter: n_holders (managers), shares, value_usd; per quarter: n_filers. Breadth = n_holders /
n_filers; breadth_chg = change in breadth from the previous quarter (Chen, Hong and Stein 2002 use managers that file
in both quarters; this uses all filers, a close approximation).
CUSIPs are mapped to tickers with OpenFIGI (public identifiers only; keyless limit 25 requests/min, 10 per request);
the map is cached in data/raw/openfigi/cusip_map.parquet and only new CUSIPs are requested.
Writes equity/exchange/USA/inst_13f_quarterly.parquet.
"""
from __future__ import annotations

import io
import json
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd
import requests

from country_data.equity.prices import equity_dir

FIGI_URL = "https://api.openfigi.com/v3/mapping"
MIN_HOLDERS = 5  # map only CUSIPs held by at least this many managers in some quarter


def _tsv(z: zipfile.ZipFile, name: str, usecols: list[str]) -> pd.DataFrame:
    n = [x for x in z.namelist() if x.upper().endswith(name + ".TSV")][0]
    with z.open(n) as fh:
        return pd.read_csv(fh, sep="\t", usecols=usecols, dtype=str, quoting=3, on_bad_lines="skip")


def parse_zip(path: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    with zipfile.ZipFile(path) as z:
        sub = _tsv(z, "SUBMISSION", ["ACCESSION_NUMBER", "FILING_DATE", "SUBMISSIONTYPE", "CIK", "PERIODOFREPORT"])
        sub = sub[sub["SUBMISSIONTYPE"] == "13F-HR"].copy()
        sub["filed"] = pd.to_datetime(sub["FILING_DATE"], format="%d-%b-%Y", errors="coerce")
        sub["period"] = pd.to_datetime(sub["PERIODOFREPORT"], format="%d-%b-%Y", errors="coerce")
        sub = sub[(sub["filed"] - sub["period"]).dt.days.between(0, 47)]
        info = _tsv(z, "INFOTABLE", ["ACCESSION_NUMBER", "NAMEOFISSUER", "TITLEOFCLASS", "CUSIP", "FIGI", "VALUE",
                                     "SSHPRNAMT", "SSHPRNAMTTYPE", "PUTCALL"])
    info = info[(info["SSHPRNAMTTYPE"] == "SH") & info["PUTCALL"].isna()]
    info = info.merge(sub[["ACCESSION_NUMBER", "CIK", "filed", "period"]], on="ACCESSION_NUMBER")
    info["CUSIP"] = info["CUSIP"].str.upper().str.strip().str.zfill(9)
    v = pd.to_numeric(info["VALUE"], errors="coerce")
    info["shares"] = pd.to_numeric(info["SSHPRNAMT"], errors="coerce")
    # Unit errors are common: before 2023-01-03 VALUE should be thousand USD but some filers report USD, and after it
    # some still report thousands. Compare each row's implied price with the median across holders of that security
    # and quarter; a ratio beyond 300x marks a row reported in the other unit.
    px = v / info["shares"].where(info["shares"] > 0)
    ratio = px / px.groupby([info["period"], info["CUSIP"]]).transform("median")
    old = info["filed"] < "2023-01-03"
    in_usd = (old & (ratio > 300)) | (~old & ~(ratio < 1 / 300))
    info["value_usd"] = v.where(in_usd, v * 1000)
    # one manager can report a security on several lines (sub-advisers): count it once
    per = info.groupby(["period", "CUSIP", "CIK"], as_index=False).agg(shares=("shares", "sum"), value_usd=("value_usd", "sum"))
    agg = per.groupby(["period", "CUSIP"], as_index=False).agg(n_holders=("CIK", "nunique"), shares=("shares", "sum"),
                                                                value_usd=("value_usd", "sum"))
    filers = sub.groupby("period", as_index=False)["CIK"].nunique().rename(columns={"CIK": "n_filers"})
    names = (info.groupby("CUSIP").agg(name=("NAMEOFISSUER", lambda s: s.mode().iat[0] if len(s.mode()) else s.iat[0]),
                                       title=("TITLEOFCLASS", lambda s: s.mode().iat[0] if len(s.mode()) else s.iat[0]),
                                       figi=("FIGI", lambda s: s.dropna().iat[0] if s.notna().any() else None))
             .reset_index())
    return agg, filers, names


def parse(root: Path, workers: int = 2, log=print) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    files = sorted((Path(root) / "raw" / "sec_13f").glob("*.zip"))
    aggs, filers, names = [], [], []
    with ProcessPoolExecutor(workers) as ex:
        for f, (a, fl, nm) in zip(files, ex.map(parse_zip, files)):
            aggs.append(a), filers.append(fl), names.append(nm)
            log(f"{f.name}: {len(a):,} security-quarters")
    agg = pd.concat(aggs).groupby(["period", "CUSIP"], as_index=False).sum(numeric_only=True)
    fl = pd.concat(filers).groupby("period", as_index=False)["n_filers"].sum()
    nm = pd.concat(names).drop_duplicates("CUSIP", keep="last")
    return agg, fl, nm


def map_cusips(root: Path, cusips: list[str], log=print, api_key: str | None = None) -> pd.DataFrame:
    """OpenFIGI CUSIP -> ticker for US-listed equity; cached and resumable."""
    cache_dir = Path(root) / "raw" / "openfigi"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / "cusip_map.parquet"
    known = pd.read_parquet(cache) if cache.exists() else pd.DataFrame(columns=["cusip", "ticker", "name_figi",
                                                                                "security_type", "exch", "figi"])
    done = set(known["cusip"])  # built once: inside the comprehension it was rebuilt per CUSIP (minutes of CPU)
    todo = [c for c in dict.fromkeys(cusips) if c not in done]
    log(f"OpenFIGI: {len(known):,} cached, {len(todo):,} to map")
    per_req, pause = (100, 0.25) if api_key else (10, 2.5)  # 25 requests a minute without a key
    headers = {"Content-Type": "application/json", **({"X-OPENFIGI-APIKEY": api_key} if api_key else {})}
    rows, t0 = [], time.time()
    for i in range(0, len(todo), per_req):
        batch = todo[i:i + per_req]
        jobs = [{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in batch]
        for attempt in range(60):  # rides out rate limits and network drops (e.g. the laptop sleeping)
            try:
                r = requests.post(FIGI_URL, headers=headers, data=json.dumps(jobs), timeout=60)
            except requests.exceptions.RequestException as e:
                log(f"OpenFIGI: {type(e).__name__}, retrying in 60s")
                time.sleep(60)
                continue
            if r.status_code == 429 or r.status_code >= 500:  # rate limit or a temporary server outage
                if r.status_code >= 500:
                    log(f"OpenFIGI: HTTP {r.status_code}, retrying")
                time.sleep(min(30 * (attempt + 1), 300))
                continue
            r.raise_for_status()
            break
        else:
            raise RuntimeError("OpenFIGI unreachable after 60 attempts; progress is cached, rerun to continue")
        for c, res in zip(batch, r.json()):
            d = (res.get("data") or [None])[0]
            rows.append({"cusip": c, "ticker": d.get("ticker") if d else None, "name_figi": d.get("name") if d else None,
                         "security_type": d.get("securityType") if d else None, "exch": d.get("exchCode") if d else None,
                         "figi": d.get("figi") if d else None})
        if len(rows) >= 2000 or i + per_req >= len(todo):
            known = pd.concat([known, pd.DataFrame(rows)], ignore_index=True)
            known.to_parquet(cache, index=False)
            rows = []
            log(f"OpenFIGI: {min(i + per_req, len(todo)):,}/{len(todo):,} ({time.time() - t0:.0f}s)")
        time.sleep(pause)
    return known


def build(root: Path, log=print, workers: int = 2) -> dict:
    root = Path(root)
    out = equity_dir(root) / "exchange" / "USA"
    saved = [out / f"inst_13f_{x}.parquet" for x in ("by_cusip", "filers", "cusips")]
    newest_raw = max((f.stat().st_mtime for f in (root / "raw" / "sec_13f").glob("*.zip")), default=0)
    if all(f.exists() for f in saved) and min(f.stat().st_mtime for f in saved) > newest_raw:
        agg, fl, nm = (pd.read_parquet(f) for f in saved)  # no new quarters since the last parse: reuse it
        log(f"13F: reusing the parsed aggregates ({len(agg):,} security-quarters)")
    else:
        agg, fl, nm = parse(root, workers, log)
        for df, f in zip((agg, fl, nm), saved):
            df.to_parquet(f, index=False)
    keep = agg.groupby("CUSIP")["n_holders"].max()
    cusips = sorted(keep[keep >= MIN_HOLDERS].index)
    log(f"13F: {agg['period'].nunique()} quarters, {agg['CUSIP'].nunique():,} CUSIPs, {len(cusips):,} held by >= {MIN_HOLDERS} managers")
    from country_data.filings.sec import local_setting
    mp = map_cusips(root, cusips, log, api_key=local_setting("openfigi_api_key"))
    mp = mp[mp["ticker"].notna()].drop_duplicates("cusip")
    q = agg.merge(fl, on="period").merge(mp[["cusip", "ticker", "security_type"]], left_on="CUSIP", right_on="cusip")
    q["symbol"] = q["ticker"].str.replace("/", "-", regex=False).str.replace(".", "-", regex=False)
    q["breadth"] = q["n_holders"] / q["n_filers"]
    q = q.sort_values(["CUSIP", "period"])
    prev = q.groupby("CUSIP")["period"].shift(1)
    consecutive = prev == q["period"] - pd.offsets.QuarterEnd(1)
    q["breadth_chg"] = (q["breadth"] - q.groupby("CUSIP")["breadth"].shift(1)).where(consecutive)
    q["known_from"] = q["period"] + pd.Timedelta(days=47)
    cols = ["period", "known_from", "CUSIP", "symbol", "security_type", "n_holders", "n_filers", "breadth",
            "breadth_chg", "shares", "value_usd"]
    q[cols].to_parquet(out / "inst_13f_quarterly.parquet", index=False)
    res = {"quarters": int(q["period"].nunique()), "securities": int(q["CUSIP"].nunique()),
           "symbols": int(q["symbol"].nunique()), "rows": int(len(q))}
    log(f"13F: {res['rows']:,} security-quarters, {res['symbols']:,} tickers -> {out / 'inst_13f_quarterly.parquet'}")
    return res
