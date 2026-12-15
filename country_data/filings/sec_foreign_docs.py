"""Non-US companies' reports filed with the SEC: 6-K current reports (earnings releases, results presentations, call
transcripts when the company files them) for issuers whose business address is in one of the store's markets.

  python -m country_data exchange foreign-docs [--since 2015-01-01] [--limit N]

Queue (from exchange/USA/sec_foreign_filings.parquet, built by sec.write_foreign): companies still listed first, then
6-Ks whose own description says results / earnings, newest first. For each filing the 6-K document itself and its
EX-99 exhibits are kept as text in data/raw/sec_foreign/<cik>/<accession>.json.gz, with the acceptance time, so a
model sees a report only from when the SEC received it. 20-F/40-F annual reports are a later pass (much larger).
Paced at 1.5 requests a second by default, so with the US earnings workers (8/s) the machine stays under the SEC's
10/s; with --workers N --rate R, N workers share R requests a second (each takes the accessions that hash to it).
"""
from __future__ import annotations

import gzip
import json
import time
from pathlib import Path

import pandas as pd
import requests

from country_data.filings.sec_earnings_docs import ROW, Throttle, html_to_text

RATE = 1.5


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "sec_foreign"


def documents(index_html: str) -> list[tuple[str, str]]:
    """(type, href) of the 6-K document and its EX-99 exhibits, graphics and PDFs skipped."""
    out = []
    for _desc, href, name, typ in ROW.findall(index_html):
        t = typ.strip().upper()
        if (t.startswith("EX-99") or t.startswith("6-K")) and name.lower().endswith((".htm", ".html", ".txt")):
            out.append((t, href))
    return out


def queue(root: Path, since: str | None = None) -> pd.DataFrame:
    from country_data.core.catalogue import load_countries
    ex = Path(root) / "curated" / "equity" / "exchange" / "USA"
    f = pd.read_parquet(ex / "sec_foreign_filings.parquet")
    iss = pd.read_parquet(ex / "sec_foreign_issuers.parquet", columns=["cik", "name", "tickers", "country_iso3"])
    markets = {c.iso3 for c in load_countries()}
    iss = iss[iss["country_iso3"].isin(markets)]
    f = f[f["form"].str.startswith("6-K")].merge(iss, on="cik")
    if since:
        f = f[f["filed"] >= since]
    f["listed"] = f["tickers"].fillna("") != ""
    return f.sort_values(["listed", "earnings", "filed"], ascending=[False, False, False])


def run(root: Path, since: str | None = None, limit: int | None = None, log=print, worker: int = 0, workers: int = 1,
        rate: float = RATE) -> dict:
    import zlib
    from country_data.filings.sec import user_agent
    h = {"User-Agent": user_agent()}
    q = queue(root, since)
    if workers > 1:
        q = q[q["accession"].map(lambda a: zlib.crc32(a.encode()) % workers) == worker]
    throttle, session = Throttle(rate / workers), requests.Session()
    done = fetched = failed = 0
    for row in q.itertuples():
        path = raw_dir(root) / row.cik / f"{row.accession}.json.gz"
        if path.exists():
            done += 1
            continue
        if limit is not None and fetched >= limit:
            break
        base = f"https://www.sec.gov/Archives/edgar/data/{int(row.cik)}/{row.accession.replace('-', '')}"
        try:
            throttle.wait()
            r = session.get(f"{base}/{row.accession}-index.htm", headers=h, timeout=60)
            r.raise_for_status()
            docs = []
            for typ, href in documents(r.text):
                throttle.wait()
                d = session.get(f"https://www.sec.gov{href}", headers=h, timeout=60)
                if d.status_code == 200:
                    docs.append({"type": typ, "name": href.rsplit("/", 1)[-1], "text": html_to_text(d.text)})
        except requests.RequestException as e:  # not recorded: a rerun tries it again
            failed += 1
            log(f"{row.cik} {row.accession}: {type(e).__name__}")
            time.sleep(5)
            continue
        doc = {"cik": row.cik, "accession": row.accession, "form": row.form, "filed": row.filed,
               "accepted": row.accepted, "name": row.name, "country_iso3": row.country_iso3,
               "doc_desc": row.doc_desc, "documents": docs}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")  # write then rename: a crash mid-write must not leave a file the rerun skips
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(doc, fh)
        tmp.replace(path)
        fetched += 1
        if fetched % 500 == 0:
            log(f"{fetched:,} 6-Ks fetched ({done:,} already stored, {failed} failed); last {row.country_iso3} {row.filed}")
    log(f"foreign docs: {fetched:,} fetched, {done:,} already stored, {failed} failed, {len(q):,} in the queue")
    return {"fetched": fetched, "stored_before": done, "failed": failed, "queue": len(q)}
