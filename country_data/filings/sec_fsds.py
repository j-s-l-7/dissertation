"""US annual figures read off the face financial statements in the SEC Financial Statement Data Sets, to check
and fill the figures taken from companyfacts (plan: "other sources for more accurate data").

  python -m country_data bulk sec_fsds      # quarterly ZIPs from 2009 Q1 (data/raw/sec_fsds)
  python -m country_data fsds               # parse, compare, write

Why: companyfacts gives each concept separately, so a company that reports revenue under its own custom tag (banks,
insurers, many REITs) has no "revenue" there. The data sets keep the statements as presented (pre.txt: statement,
line order, the company's own label) with every number as filed (num.txt, custom tags included) and the exact
acceptance time (sub.txt). For each annual report (10-K, 20-F, 40-F and amendments) this module takes, from the
income statement, balance sheet and cash-flow statement as presented (no segments, no co-registrants):
  revenue        the first standard revenue tag on the income statement, else the first line labelled
                 "total revenue(s)" / "net sales" / "revenue(s)"
  net_income     NetIncomeLoss, else ProfitLoss, else the line labelled "net income attributable to ..." / "net income"
  equity         StockholdersEquity, else the line labelled "total stockholders'/shareholders' equity"
  total_assets   Assets
Writes exchange/USA/sec_fsds_annual.parquet (cik, adsh, form, period end, filed, accepted, metric, value, tag,
label, how it was found) and exchange/USA/sec_annual_checked.parquet: the companyfacts figure next to the face-
statement figure with their relative difference, plus a filled value (companyfacts when present, else the face
statement) and its source.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir

ANNUAL = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A", "10-KT"}
STD = {
    "revenue": ("IS", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                       "RevenueFromContractWithCustomerIncludingAssessedTax", "Revenue"]),
    "net_income": ("IS", ["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss",
                          "NetIncomeLossAvailableToCommonStockholdersBasic"]),
    "equity": ("BS", ["StockholdersEquity", "EquityAttributableToOwnersOfParent",
                      "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "Equity"]),
    "total_assets": ("BS", ["Assets"]),
}
LABEL = {
    "revenue": re.compile(r"^\s*(total\s+)?(net\s+)?(revenues?|sales|net sales and revenues?|revenues?, net)\s*$", re.I),
    "net_income": re.compile(r"^\s*net (income|earnings|profit)( \(loss\))?( attributable to [^,]*(common|parent|shareholders|stockholders)[^,]*)?\s*$", re.I),
    "equity": re.compile(r"^\s*total (stockholders|shareholders)['’]? equity\s*$", re.I),
    "total_assets": re.compile(r"^\s*total assets\s*$", re.I),
}


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "sec_fsds"


def parse_quarter(path: Path) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        sub = pd.read_csv(z.open("sub.txt"), sep="\t", dtype=str, usecols=["adsh", "cik", "form", "period", "fy", "fp",
                                                                           "filed", "accepted"])
        sub = sub[sub["form"].isin(ANNUAL)]
        if sub.empty:
            return pd.DataFrame()
        keep = set(sub["adsh"])
        pre = pd.read_csv(z.open("pre.txt"), sep="\t", dtype=str, usecols=["adsh", "stmt", "line", "inpth", "tag", "plabel"])
        pre = pre[pre["adsh"].isin(keep) & pre["stmt"].isin(["IS", "BS"]) & (pre["inpth"] == "0")]
        num = pd.read_csv(z.open("num.txt"), sep="\t", dtype=str, usecols=["adsh", "tag", "ddate", "qtrs", "uom",
                                                                           "segments", "coreg", "value"])
    num = num[num["adsh"].isin(keep) & num["segments"].isna() & num["coreg"].isna()]
    num["value"] = pd.to_numeric(num["value"], errors="coerce")
    sub["period"] = sub["period"].astype(str)
    num = num.merge(sub[["adsh", "period"]], on="adsh")
    # the reporting period's own column: balance sheet at period end (qtrs 0), flows over the year (qtrs 4)
    num = num[num["ddate"] == num["period"]]
    pre["line"] = pd.to_numeric(pre["line"], errors="coerce")
    face = pre.merge(num, on=["adsh", "tag"])
    face = face[((face["stmt"] == "BS") & (face["qtrs"] == "0")) | ((face["stmt"] == "IS") & (face["qtrs"] == "4"))]
    face = face.sort_values(["adsh", "stmt", "line"])
    rows = []
    for adsh, g in face.groupby("adsh", sort=False):
        for metric, (stmt, tags) in STD.items():
            gs = g[g["stmt"] == stmt]
            hit, how = None, None
            for t in tags:
                m = gs[gs["tag"] == t]
                if len(m):
                    hit, how = m.iloc[0], "standard tag"
                    break
            if hit is None:
                m = gs[gs["plabel"].fillna("").str.match(LABEL[metric])]
                if len(m):
                    hit, how = m.iloc[0], "statement label"
            if hit is not None:
                rows.append({"adsh": adsh, "metric": metric, "value": float(hit["value"]), "uom": hit["uom"],
                             "tag": hit["tag"], "label": hit["plabel"], "how": how})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.merge(sub, on="adsh", how="left")


def _safe_parse(path: str) -> tuple[str, pd.DataFrame | str]:
    try:
        return Path(path).name, parse_quarter(Path(path))
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        return Path(path).name, f"{type(e).__name__} {str(e)[:80]}"


def run(root: Path, workers: int = 4, log=print) -> dict:
    from concurrent.futures import ProcessPoolExecutor
    files = sorted(str(f) for f in raw_dir(root).glob("*.zip"))
    parts = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for name, p in ex.map(_safe_parse, files):
            if isinstance(p, str):
                log(f"{name}: {p}")
                continue
            parts.append(p)
            log(f"{name}: {p['adsh'].nunique() if len(p) else 0:,} annual reports")
    fs = pd.concat(parts, ignore_index=True)
    fs["cik"] = fs["cik"].astype(str).str.zfill(10)
    fs["end"] = pd.to_datetime(fs["period"], format="%Y%m%d", errors="coerce").dt.date.astype(str)
    fs["filed"] = pd.to_datetime(fs["filed"], format="%Y%m%d", errors="coerce").dt.date.astype(str)
    # an amendment repeats a period: keep the first report of each company and period (as first filed)
    fs = fs.sort_values("filed").drop_duplicates(["cik", "end", "metric"], keep="first")
    usa = equity_dir(root) / "exchange" / "USA"
    fs.to_parquet(usa / "sec_fsds_annual.parquet", index=False)
    a = pd.read_parquet(usa / "sec_annual.parquet")
    a = a[a["metric"].isin(STD)][["cik", "metric", "end", "val", "filed", "concept"]]
    both = a.merge(fs[["cik", "metric", "end", "value", "tag", "label", "how", "filed", "accepted"]],
                   on=["cik", "metric", "end"], how="outer", suffixes=("_facts", "_face"))
    both["rel_diff"] = (both["val"] - both["value"]).abs() / both["value"].abs().where(both["value"] != 0)
    both["filled"] = both["val"].where(both["val"].notna(), both["value"])
    both["filled_source"] = np.where(both["val"].notna(), "companyfacts", "face statement (FSDS)")
    both.to_parquet(usa / "sec_annual_checked.parquet", index=False)
    stats = []
    for metric, g in both.groupby("metric"):
        m = g.dropna(subset=["val", "value"])
        stats.append({"metric": metric, "matched": len(m), "within_0_5pct": float((m["rel_diff"] <= 0.005).mean()) if len(m) else np.nan,
                      "only_face_statement": int((g["val"].isna() & g["value"].notna()).sum()),
                      "only_companyfacts": int((g["val"].notna() & g["value"].isna()).sum())})
        log(f"{metric}: {stats[-1]}")
    return {"reports": fs["adsh"].nunique(), "stats": stats}
