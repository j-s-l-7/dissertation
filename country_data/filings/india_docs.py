"""India: earnings-call transcripts, call presentations and annual reports already collected by the Scraper project
(~/Scraper - Screener.in/data/documents/<NSE symbol>/<kind>/<label>_<hash>.jsonl.gz, one JSON line per PDF page).

Listed companies must file call transcripts and presentations with the exchanges (SEBI LODR Regulation 30 and
46), so these are primary documents. The text stays where the Scraper wrote it; this module writes an index:
  data/curated/text/india_documents.parquet   symbol (store symbol), nse_symbol, kind, label, year, month, bytes, path

`label` is the Scraper's: "apr-2025" (month of the call or presentation), "annual-report-2024", or a source tag for
files found by its fallbacks ("tijori", "discovered"). No filing time is recorded here, so a model must treat a
call document as known only after the month it is labelled with (transcripts are due within five working days).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

DOCS = Path.home() / "Scraper - Screener.in" / "data" / "documents"
KINDS = ("concall_transcript", "concall_ppt", "annual_report")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}


def index(root: Path, docs: Path = DOCS, log=print) -> pd.DataFrame:
    from country_data.equity.prices import price_path
    rows = []
    for kind in KINDS:
        for f in docs.glob(f"*/{kind}/*.jsonl.gz"):
            label = f.name.split("_", 1)[0]
            parts = label.split("-")
            year = next((int(p) for p in reversed(parts) if p.isdigit() and len(p) == 4), None)
            month = MONTHS.get(parts[0]) if kind != "annual_report" else None
            rows.append({"nse_symbol": f.parts[-3], "kind": kind, "label": label, "year": year, "month": month,
                         "bytes": f.stat().st_size, "path": str(f)})
    df = pd.DataFrame(rows)
    syms = {}
    for s in df["nse_symbol"].unique():
        listed, gone = f"{s}.NS", f"IND:{s}"
        syms[s] = listed if price_path(root, "IND", listed).exists() else gone if price_path(root, "IND", gone).exists() else None
    df["symbol"] = df["nse_symbol"].map(syms)
    out = Path(root) / "curated" / "text" / "india_documents.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    s = df.groupby("kind").agg(files=("path", "size"), companies=("nse_symbol", "nunique"))
    log(f"India documents: {len(df):,} files; linked to a stored company: {df['symbol'].notna().mean():.1%}\n{s}")
    return df
