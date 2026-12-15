"""What is in the database, counted from the files themselves: one command, one answer.

    ../venv/bin/python scripts/reports/inventory.py            # counts (about a minute)
    ../venv/bin/python scripts/reports/inventory.py --sizes    # also disk sizes (du over millions of files: 10-20 minutes)

Writes data/curated/inventory.json and prints the same numbers as Markdown tables (pasted into README.md).
Every number says what it counts. India's company documents live outside this repository, in the Scraper project
(~/Scraper - Screener.in/data/documents); their index is data/curated/text/india_documents.parquet, so they are
counted here and, with --sizes, measured where they are. India's prices are copied into data/curated, so they are
counted once, inside the repository.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
DATA = REPO / "data"
CUR = DATA / "curated"
EQ = CUR / "equity"
SCRAPER_DOCS = Path.home() / "Scraper - Screener.in" / "data" / "documents"
LAKE_SNAPSHOT = Path.home() / "Ideation-data" / "snapshots" / "20261105-e33e7986"


def rows(path: Path) -> int | None:
    return pq.ParquetFile(path).metadata.num_rows if path.exists() else None


def files(path: Path, suffix: str = "") -> int:
    n = 0
    for _root, _dirs, names in os.walk(path):
        n += sum(1 for f in names if f.endswith(suffix))
    return n


def du_gb(path: Path) -> float | None:
    if not path.exists():
        return None
    out = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True).stdout.split("\t")[0]
    return round(int(out) / 1024 / 1024, 2) if out.strip().isdigit() else None


def series() -> dict:
    from country_data.core.catalogue import STAGES
    from country_data.core.store import Store
    m = Store(DATA).series_table()
    stage_of = {layer: f"{n}. {name}" for n, (name, layers) in STAGES.items() for layer in layers}
    m["stage"] = m["layer"].map(stage_of).fillna("other")
    by = m.groupby("stage").agg(series=("code", "size"), observations=("n_obs", "sum"),
                                economies=("country_iso3", "nunique"), first=("first_date", "min"))
    return {"series": int(len(m)), "observations": int(m["n_obs"].sum()), "economies": int(m["country_iso3"].nunique()),
            "layers": int(m["layer"].nunique()), "first_date": str(m["first_date"].min()),
            "by_stage": {k: {"series": int(v.series), "observations": int(v.observations), "economies": int(v.economies),
                             "first": str(v.first)} for k, v in by.iterrows()}}


def companies() -> dict:
    by, total_files, total_rows = {}, 0, 0
    for market in sorted(p for p in (EQ / "prices").iterdir() if p.is_dir()):
        fs = [f for f in market.iterdir() if f.suffix == ".parquet"]
        n_rows = sum(pq.ParquetFile(f).metadata.num_rows for f in fs)
        by[market.name] = {"companies": len(fs), "daily_rows": n_rows}
        total_files, total_rows = total_files + len(fs), total_rows + n_rows
    cov = pd.read_parquet(EQ / "coverage.parquet") if (EQ / "coverage.parquet").exists() else pd.DataFrame()
    return {"markets": len(by), "companies_with_price_files": total_files, "daily_price_rows": total_rows,
            "delisted_with_prices": int(cov["delisted_with_prices"].fillna(0).sum()) if len(cov) else None,
            "earliest_price": str(pd.to_datetime(cov["earliest"]).min().date()) if len(cov) else None,
            "by_market": by}


def filings() -> dict:
    usa, twn, eur = EQ / "exchange" / "USA", EQ / "exchange" / "TWN", EQ / "exchange" / "EUR"
    tw = json.loads((twn / "xbrl" / "_summary.json").read_text()) if (twn / "xbrl" / "_summary.json").exists() else {}
    esef = pd.read_parquet(eur / "esef_entities.parquet") if (eur / "esef_entities.parquet").exists() else None
    ind = pd.read_parquet(CUR / "text" / "india_documents.parquet") if (CUR / "text" / "india_documents.parquet").exists() else None
    return {
        "USA (SEC EDGAR)": {
            "xbrl_facts": rows(usa / "sec_facts.parquet"),
            "filers_in_register": rows(usa / "sec_companies.parquet"),
            "earnings_release_texts_8k": rows(usa / "sec_earnings_docs.parquet"),
            "foreign_issuer_filings_register": rows(usa / "sec_foreign_filings.parquet"),
            "foreign_issuer_6k_texts": files(DATA / "raw" / "sec_foreign", ".json.gz"),
            "insider_transactions": rows(usa / "sec_insider_trans.parquet"),
            "13f_security_quarters": rows(usa / "inst_13f_quarterly.parquet"),
        },
        "Europe (ESEF annual reports)": {
            "filings": files(DATA / "raw" / "esef", ".json"),
            "facts": rows(eur / "esef_annual.parquet"),
            "companies": int(len(esef)) if esef is not None else None,
            "companies_linked_to_a_stock": int((~esef["match"].isin(["no match", "no candidates"])).sum()) if esef is not None else None,
        },
        "Taiwan (MOPS XBRL financial reports)": {
            "quarters": len(tw), "reports": sum(v.get("reports", 0) for v in tw.values()),
            "facts": sum(v.get("facts", 0) for v in tw.values()),
            "balance_check_passed": f"{sum(v.get('balance_passed', 0) for v in tw.values()):,} of "
                                    f"{sum(v.get('balance_checked', 0) for v in tw.values()):,}",
        },
        "India (exchange documents and fundamentals, from the Scraper)": {
            "documents": int(len(ind)) if ind is not None else None,
            "by_kind": ind["kind"].value_counts().to_dict() if ind is not None else None,
            "years": f"{int(ind['year'].min())}-{int(ind['year'].max())}" if ind is not None else None,
            "document_gb": round(ind["bytes"].sum() / 1e9, 2) if ind is not None else None,
            "fundamental_facts": rows(EQ / "exchange" / "IND" / "lake_fundamentals.parquet"),
        },
    }


def other() -> dict:
    pos = CUR / "positioning"
    return {
        "cftc_market_weeks": sum(rows(pos / f) or 0 for f in ("cot_legacy.parquet", "cot_tff.parquet", "cot_disagg.parquet")),
        "data_vintage_files": files(CUR / "vintages", ".parquet"),
        "country_pair_years": rows(CUR / "dyads" / "dyad_year.parquet"),
        "company_month_characteristics": sum(pq.ParquetFile(f).metadata.num_rows
                                             for f in (EQ / "characteristics").glob("*.parquet")),
    }


def main() -> None:
    sizes = "--sizes" in sys.argv
    out = {"as_of": datetime.now().isoformat(timespec="minutes"), "series": series(), "companies": companies(),
           "filings": filings(), "other": other()}
    if sizes:
        out["disk_gb"] = {"data/raw (downloads as received)": du_gb(DATA / "raw"),
                          "data/curated (cleaned tables)": du_gb(CUR),
                          "data (everything in this repository's data folder)": du_gb(DATA),
                          "India documents (Scraper project, outside this repository)": du_gb(SCRAPER_DOCS),
                          "India lake snapshot (outside this repository; prices copied into data/curated)": du_gb(LAKE_SNAPSHOT)}
    (CUR / "inventory.json").write_text(json.dumps(out, indent=1, default=str))
    s, c, f = out["series"], out["companies"], out["filings"]
    print(f"# Inventory, {out['as_of']}\n")
    print(f"- Series: {s['series']:,} in {s['layers']} layers, {s['economies']} economies, {s['observations']:,} data points, from {s['first_date']}")
    print(f"- Company prices: {c['companies_with_price_files']:,} companies in {c['markets']} markets, {c['daily_price_rows']:,} daily rows, from {c['earliest_price']}")
    for k, v in f.items():
        print(f"- {k}: " + "; ".join(f"{a.replace('_', ' ')} {b:,}" if isinstance(b, int) else f"{a.replace('_', ' ')} {b}" for a, b in v.items()))
    for k, v in out["other"].items():
        print(f"- {k.replace('_', ' ')}: {v:,}" if isinstance(v, int) else f"- {k}: {v}")
    if sizes:
        for k, v in out["disk_gb"].items():
            print(f"- Disk, {k}: {v} GB")


if __name__ == "__main__":
    main()
