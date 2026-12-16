"""Taiwan financial reports in XBRL -> one table of reported numbers per quarter.

Input: data/raw/twse_xbrl/tifrs-<YYYYQn>.zip (downloaded from MOPS by `python -m country_data bulk twse_xbrl`).
Each zip holds one file per company report: 2013Q1-2018Q4 as XBRL instance documents (.xml), from 2019Q1 as
inline XBRL (.html). 55 quarters, about 116,000 reports, 2013Q1-2026Q3.

File names: tifrs-<fr>-<m>-<industry>-<report>-<company code>-<quarter>.<xml|html>
  industry  ci general, basi banks, bd securities, fh financial holding, ins insurance, mim other (TIFRS taxonomies)
  report    cr consolidated (合併), ir individual: a company without subsidiaries (個別), er parent company only (個體);
            read from the reports' own labels
  fr, m     kept as given, not decoded

Output: data/curated/equity/exchange/TWN/xbrl/<YYYYQn>.parquet, one row per reported number (numeric fact) whose
context has no dimensions (no segment or scenario: whole-company figures, not breakdowns), with repeats within a
report dropped. Columns:
  quarter, code, industry, report, fr, m   from the file name
  concept   the element as filed, e.g. ifrs-full:Revenue (the 2013-18 files use the older prefix ifrs:)
  name      the element without its prefix, e.g. Revenue: use this to compare across years
  value     in units (inline values are multiplied by 10^scale and negated when sign="-"); a dash shown for zero is 0
  unit      e.g. TWD, shares, TWDPerShare
  decimals  as filed (-3 means rounded to thousands)
  start     first day of a period figure (empty for a point-in-time figure such as Assets)
  end       last day of a period figure, or the date of a point-in-time figure
  file      the report's file name in the zip
Q2 and Q3 reports carry both three-month and year-to-date figures, and Q4 reports carry the full year: take the
period from start and end, never from the quarter label.

A quarter is parsed again only when its zip is newer than its table, so a stopped run resumes where it was.
xbrl/_summary.json lists, per quarter: reports read, reports that failed, facts, companies, and the balance check
(Assets = Liabilities + Equity at the quarter end, within rounding) as reports checked and passed.

Link to prices: exchange/TWN/xbrl_links.parquet, one row per company code in the reports. A Taiwan code has at
most one price file: <code>.TW (TWSE main board, Yahoo), <code>.TWO (TPEx, Yahoo) or TWN:<code> (delisted, TWSE's
own files). Columns: code, symbol (empty when there is no price file: emerging-board and unlisted public companies
also file with MOPS), board, name, first_quarter, last_quarter, quarters (with a report), price_first, price_last,
quarters_priced (quarter end within the price file's dates), quarters_before_prices (mostly reports from before
the listing), quarters_after_prices (after the last price: delisted, or a stale price file).
"""
from __future__ import annotations

import json
import os
import re
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

FILE = re.compile(r"tifrs-(fr\d)-(m\d)-([a-z]+)-([a-z]+)-(\w+?)-(\d{4}Q\d)\.(xml|html)$")
CONTEXT = re.compile(r"<(?:xbrli:)?context\b[^>]*?\bid=\"([^\"]+)\"[^>]*>(.*?)</(?:xbrli:)?context>", re.S)
DIMENSIONS = re.compile(r"<(?:xbrli:)?(?:segment|scenario)\b")
INSTANT = re.compile(r"<(?:xbrli:)?instant>\s*([0-9-]+)\s*<")
START = re.compile(r"<(?:xbrli:)?startDate>\s*([0-9-]+)\s*<")
END = re.compile(r"<(?:xbrli:)?endDate>\s*([0-9-]+)\s*<")
ATTR = re.compile(r"([\w:.-]+)=\"([^\"]*)\"")
INLINE_FACT = re.compile(r"<ix:nonFraction\b([^>]*)>(.*?)</ix:nonFraction>", re.S)
XML_FACT = re.compile(r"<([A-Za-z][\w.-]*:[\w.-]+)\b([^>]*?\bunitRef=\"[^\"]*\"[^>]*?)(?<!/)>([^<]*)</\1>")
TAG = re.compile(r"<[^>]+>")
DASHES = {"-", "–", "—", "－"}
META = ["code", "industry", "report", "fr", "m", "file"]
FACT = ["concept", "name", "value", "unit", "decimals", "start", "end"]


def _contexts(text: str) -> dict[str, tuple[str | None, str | None]]:
    """Context id -> (start, end) for contexts without dimensions; an instant has start None."""
    out = {}
    for cid, body in CONTEXT.findall(text):
        if DIMENSIONS.search(body):
            continue
        inst = INSTANT.search(body)
        if inst:
            out[cid] = (None, sys.intern(inst.group(1)))
        else:
            s, e = START.search(body), END.search(body)
            if s and e:
                out[cid] = (sys.intern(s.group(1)), sys.intern(e.group(1)))
    return out


def _inline_value(a: dict, inner: str) -> float | None:
    if a.get("xsi:nil") == "true":
        return None
    text = TAG.sub("", inner).replace(" ", "").replace(" ", "").strip().strip("()")
    fmt = a.get("format", "")
    if text in DASHES or (text == "" and "zero" in fmt):
        value = 0.0
    else:
        text = text.replace(".", "").replace(",", ".") if "comma" in fmt else text.replace(",", "")
        try:
            value = float(text)
        except ValueError:
            return None
    value *= 10.0 ** int(a.get("scale") or 0)
    return -value if a.get("sign") == "-" else value


def parse_report(name: str, text: str) -> list[tuple]:
    """Whole-company numeric facts of one report: (concept, name, value, unit, decimals, start, end)."""
    ctx, seen, rows = _contexts(text), set(), []
    if name.endswith(".html"):
        facts = ((a.get("name", ""), a, inner) for a, inner in
                 ((dict(ATTR.findall(attrs)), inner) for attrs, inner in INLINE_FACT.findall(text)))
    else:
        facts = ((concept, dict(ATTR.findall(attrs)), inner) for concept, attrs, inner in XML_FACT.findall(text))
    for concept, a, inner in facts:
        period = ctx.get(a.get("contextRef", ""))
        if not concept or period is None:
            continue
        unit = a.get("unitRef", "")
        key = (concept, a.get("contextRef"), unit)
        if key in seen:
            continue
        seen.add(key)
        if name.endswith(".html"):
            value = _inline_value(a, inner)
        else:
            try:
                value = float(inner.strip())
            except ValueError:
                value = None
        if value is None:
            continue
        concept = sys.intern(concept)
        rows.append((concept, sys.intern(concept.rsplit(":", 1)[-1]), value, sys.intern(unit),
                     sys.intern(a.get("decimals", "")), period[0], period[1]))
    return rows


def _balance(df: pd.DataFrame, quarter: str) -> dict:
    """Assets = Liabilities + Equity at the quarter end, per report, within rounding (2,000 or 0.01% of assets)."""
    end = pd.Period(quarter, "Q").to_timestamp(how="end").normalize()
    b = df[(df["end"] == end) & df["start"].isna() & df["name"].isin(["Assets", "Liabilities", "Equity"])]
    piv = b.pivot_table(index="file", columns="name", values="value", aggfunc="first", observed=True)
    if not {"Assets", "Liabilities", "Equity"} <= set(piv.columns):
        return {"balance_checked": 0, "balance_passed": 0}
    piv = piv[["Assets", "Liabilities", "Equity"]].dropna()
    gap = (piv["Assets"] - piv["Liabilities"] - piv["Equity"]).abs()
    ok = gap <= np.maximum(2000.0, piv["Assets"].abs() * 1e-4)
    return {"balance_checked": int(len(piv)), "balance_passed": int(ok.sum())}


def parse_quarter(zip_path: Path, out_path: Path) -> dict:
    quarter = zip_path.stem.split("-")[-1]
    meta, facts, failed = [], [], []
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            m = FILE.search(info.filename)
            if not m:
                failed.append(info.filename)
                continue
            try:
                rows = parse_report(info.filename, z.read(info).decode("utf-8", errors="replace"))
            except Exception:  # a broken report is listed in the summary, the quarter goes on
                failed.append(info.filename)
                continue
            fr, mm, industry, report, code = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
            meta.append(((code, industry, report, fr, mm, info.filename), len(rows)))
            facts.extend(rows)
    df = pd.DataFrame(facts, columns=FACT)
    for i, col in enumerate(META):
        df[col] = np.repeat([mt[0][i] for mt in meta], [mt[1] for mt in meta]) if meta else []
    df.insert(0, "quarter", quarter)
    for col in ("start", "end"):
        df[col] = pd.to_datetime(df[col], errors="coerce")
    for col in ("quarter", "code", "industry", "report", "fr", "m", "file", "concept", "name", "unit", "decimals"):
        df[col] = df[col].astype("category")
    df = df[["quarter", *META[:5], *FACT, "file"]]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, out_path)
    return {"quarter": quarter, "reports": len(meta), "failed": len(failed), "failed_files": failed[:20],
            "facts": int(len(df)), "companies": int(df["code"].nunique()), **_balance(df, quarter)}


def run(root: Path, workers: int = 4, log=print) -> dict:
    from country_data.equity.exchanges import exchange_dir
    src, out = Path(root) / "raw" / "twse_xbrl", exchange_dir(root, "TWN") / "xbrl"
    summary_path = out / "_summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    zips = sorted(src.glob("tifrs-*.zip"), reverse=True)  # newest first
    todo = []
    for z in zips:
        target = out / f"{z.stem.split('-')[-1]}.parquet"
        if not (target.exists() and target.stat().st_mtime >= z.stat().st_mtime):
            todo.append((z, target))
    log(f"TWSE XBRL: {len(zips)} quarters on disk, {len(zips) - len(todo)} already parsed, {len(todo)} to parse "
        f"with {workers} processes")
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(parse_quarter, z, t): z for z, t in todo}
        for f in as_completed(futures):
            try:
                r = f.result()
            except Exception as e:  # keep going; the quarter is retried on the next run
                log(f"  {futures[f].name}: FAILED {type(e).__name__}: {e}")
                continue
            summary[r["quarter"]] = r
            log(f"  {r['quarter']}: {r['reports']:,} reports ({r['failed']} failed), {r['facts']:,} facts, "
                f"{r['companies']:,} companies; balance check {r['balance_passed']:,}/{r['balance_checked']:,}")
            tmp = summary_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(sorted(summary.items())), indent=1, ensure_ascii=False))
            os.replace(tmp, summary_path)
    total = {k: sum(v.get(k, 0) for v in summary.values())
             for k in ("reports", "failed", "facts", "balance_checked", "balance_passed")}
    log(f"TWSE XBRL: {len(summary)} quarters, {total['reports']:,} reports ({total['failed']} failed), "
        f"{total['facts']:,} facts; balance check {total['balance_passed']:,}/{total['balance_checked']:,}")
    link(root, log=log)
    return total


BOARDS = {".TW": "TWSE", ".TWO": "TPEx", "TWN:": "TWSE (delisted)"}


def link(root: Path, log=print) -> pd.DataFrame:
    """Company code in the reports -> the Taiwan price file symbol, with how many report quarters have prices."""
    from country_data.equity.exchanges import exchange_dir
    from country_data.equity.prices import equity_dir
    out = exchange_dir(root, "TWN")
    seen = []
    for f in sorted((out / "xbrl").glob("*Q*.parquet")):
        codes = pd.read_parquet(f, columns=["code"])["code"].astype(str).unique()
        seen.append(pd.DataFrame({"code": codes, "quarter": f.stem}))
    rep = pd.concat(seen, ignore_index=True)
    rep["q_end"] = pd.PeriodIndex(rep["quarter"], freq="Q").end_time.normalize()
    eq = equity_dir(root)
    stats = pd.read_parquet(eq / "company_stats.parquet", columns=["symbol", "iso3", "first_date", "last_date"])
    stats = stats[stats["iso3"] == "TWN"]
    names = pd.concat([pd.read_parquet(eq / "company.parquet", columns=["symbol", "name"]),
                       pd.read_parquet(eq / "exchange_companies.parquet", columns=["symbol", "name"])])
    names = names.drop_duplicates("symbol").set_index("symbol")["name"]
    by_code = {}
    for s in stats["symbol"]:
        code = s[4:] if s.startswith("TWN:") else s.rsplit(".", 1)[0]
        by_code.setdefault(code, []).append(s)
    clash = {c: v for c, v in by_code.items() if len(v) > 1}
    if clash:  # never seen so far; keep the main-board file and say so
        log(f"  codes with more than one price file: {clash}")
    pick = {c: sorted(v, key=lambda s: (not s.endswith(".TW"), s))[0] for c, v in by_code.items()}
    rep["symbol"] = rep["code"].map(pick)
    rep = rep.merge(stats[["symbol", "first_date", "last_date"]], on="symbol", how="left")
    first, last = pd.to_datetime(rep["first_date"]), pd.to_datetime(rep["last_date"])
    rep["priced"] = (rep["q_end"] >= first) & (rep["q_end"] <= last)
    rep["before"] = rep["q_end"] < first
    rep["after"] = rep["q_end"] > last
    g = rep.groupby("code", sort=True)
    df = pd.DataFrame({"symbol": g["symbol"].first(), "first_quarter": g["quarter"].min(),
                       "last_quarter": g["quarter"].max(), "quarters": g.size(),
                       "price_first": g["first_date"].first(), "price_last": g["last_date"].first(),
                       "quarters_priced": g["priced"].sum(), "quarters_before_prices": g["before"].sum(),
                       "quarters_after_prices": g["after"].sum()}).reset_index()
    df["board"] = df["symbol"].map(lambda s: next((b for k, b in BOARDS.items()
                                                   if isinstance(s, str) and (s.endswith(k) or s.startswith(k))), None))
    df["name"] = df["symbol"].map(names)
    df = df[["code", "symbol", "board", "name", "first_quarter", "last_quarter", "quarters", "price_first",
             "price_last", "quarters_priced", "quarters_before_prices", "quarters_after_prices"]]
    df.to_parquet(out / "xbrl_links.parquet", index=False)
    linked = df["symbol"].notna()
    unused = sorted(set(pick) - set(df["code"]))
    log(f"TWSE XBRL links: {linked.sum():,} of {len(df):,} company codes have a price file "
        f"({df['board'].value_counts().to_dict()}); {int(df['quarters_priced'].sum()):,} of "
        f"{int(df.loc[linked, 'quarters'].sum()):,} linked company-quarters have prices at the quarter end; "
        f"{len(unused):,} Taiwan price files have no report")
    return df
