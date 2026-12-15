"""US earnings releases and management commentary filed with the SEC (8-K Item 2.02 exhibits).

  python -m country_data exchange earnings-docs [--since 2024-01-01] [--limit N]

For each earnings 8-K in exchange/USA/sec_earnings_events.parquet (from `exchange sec-8k`) whose filer maps to a
company in the price universe, the filing's EX-99 exhibits are fetched: EX-99.1 is usually the press release,
EX-99.2 often CFO commentary, prepared remarks or slides as text. Each filing is stored once as
data/raw/sec_earnings/<cik>/<accession>.json.gz (text with the acceptance time), so reruns only add new filings.
Order: newest year first, largest companies first within a year, back to March 2003 (Item 12, then Item 2.02 from
August 2004). Each exhibit's complete text is stored. Paced at about 5 requests a second with the SEC User-Agent
from config/local.toml (the SEC's limit is 10).

Not collected: earnings-call transcripts. They are written and owned by transcript services (no free, licensed
bulk source); the commentary companies file themselves is what this module keeps.
"""
from __future__ import annotations

import gzip
import html
import json
import re
import time
from pathlib import Path

import pandas as pd
import requests

from country_data.equity.prices import equity_dir

PAUSE = 0.1
TOTAL_RATE = 8.0  # requests a second across all workers (the SEC allows 10 per machine)
ROW = re.compile(r'<td scope="row">([^<]*)</td>\s*<td scope="row"><a href="([^"]+)">([^<]+)</a></td>\s*'
                 r'<td scope="row">([^<]*)</td>', re.S)


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "sec_earnings"


def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)</td>|</th>", " | ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>|</li>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip()


def exhibits(index_html: str) -> list[tuple[str, str]]:
    """(type, href) of EX-99 documents in a filing's -index.htm, graphics and PDFs skipped."""
    out = []
    for _desc, href, name, typ in ROW.findall(index_html):
        if typ.strip().upper().startswith("EX-99") and name.lower().endswith((".htm", ".html", ".txt")):
            out.append((typ.strip().upper(), href))
    return out


class Throttle:
    """At most `rate` requests a second from this process."""

    def __init__(self, rate: float):
        self.gap, self.last = 1.0 / rate, 0.0

    def wait(self):
        now = time.monotonic()
        if now - self.last < self.gap:
            time.sleep(self.gap - (now - self.last))
        self.last = time.monotonic()


def fetch_filing(cik: str, accession: str, headers: dict, session=None, throttle: Throttle | None = None) -> dict:
    s = session or requests
    throttle = throttle or Throttle(1 / PAUSE)
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
    throttle.wait()
    r = s.get(f"{base}/{accession}-index.htm", headers=headers, timeout=60)
    r.raise_for_status()
    docs = []
    for typ, href in exhibits(r.text):
        throttle.wait()
        d = s.get(f"https://www.sec.gov{href}", headers=headers, timeout=60)
        if d.status_code == 200:
            docs.append({"type": typ, "name": href.rsplit("/", 1)[-1], "text": html_to_text(d.text)})
    return {"cik": cik, "accession": accession, "exhibits": docs}


def queue(root: Path, since: str | None = None, scope: str = "universe") -> pd.DataFrame:
    """Earnings 8-Ks, newest year first and largest company first within a year (from `since` when given).
    scope "universe": companies in today's price universe; "all": every filer, including companies that have since
    delisted, merged or gone private (no ticker today), so the text history carries no survivorship bias."""
    d = equity_dir(root)
    ev = pd.read_parquet(d / "exchange" / "USA" / "sec_earnings_events.parquet")
    co = pd.read_parquet(d / "company.parquet", columns=["symbol", "iso3", "market_cap"])
    co = co[co["iso3"] == "USA"]
    ev["symbol"] = ev["ticker_now"].str.replace(".", "-", regex=False)
    ev = ev.merge(co[["symbol", "market_cap"]], on="symbol", how="inner" if scope == "universe" else "left")
    if since:
        ev = ev[ev["filed"] >= since]
    ev["year"] = ev["filed"].str[:4]
    return ev.sort_values(["year", "market_cap", "filed"], ascending=[False, False, False], na_position="last")


def run(root: Path, since: str | None = None, limit: int | None = None, worker: int = 0, workers: int = 1,
        log=print, scope: str = "universe") -> dict:
    """Worker `worker` of `workers` takes the filings whose accession hashes to it, and paces itself at
    TOTAL_RATE / workers requests a second, so all workers together stay under the SEC limit."""
    import zlib
    from country_data.filings.sec import user_agent
    h = {"User-Agent": user_agent()}
    q = queue(root, since, scope)
    if workers > 1:
        q = q[q["accession"].map(lambda a: zlib.crc32(a.encode()) % workers) == worker]
    throttle = Throttle(TOTAL_RATE / workers)
    out_root = raw_dir(root)
    session = requests.Session()
    done = fetched = failed = 0
    for row in q.itertuples():
        path = out_root / row.cik / f"{row.accession}.json.gz"
        if path.exists():
            done += 1
            continue
        if limit is not None and fetched >= limit:
            break
        try:
            doc = fetch_filing(row.cik, row.accession, h, session, throttle)
        except requests.RequestException as e:
            failed += 1
            log(f"{row.symbol} {row.accession}: {type(e).__name__}")
            time.sleep(5)
            continue
        doc.update({"symbol": row.symbol, "filed": row.filed, "accepted_et": row.accepted_et, "timing": row.timing,
                    "event_day": str(row.event_day)})
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")  # write then rename: a crash mid-write must not leave a file the rerun skips
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(doc, f)
        tmp.replace(path)
        fetched += 1
        if fetched % 500 == 0:
            log(f"{fetched:,} filings fetched ({done:,} already stored, {failed} failed); last {row.symbol} {row.filed}")
    log(f"earnings docs: {fetched:,} fetched, {done:,} already stored, {failed} failed, {len(q):,} in the queue")
    return {"fetched": fetched, "stored_before": done, "failed": failed, "queue": len(q)}


def index(root: Path) -> pd.DataFrame:
    """One row per stored filing (no text): symbol, filed, timing, exhibit types and text length."""
    rows = []
    for f in raw_dir(root).glob("*/*.json.gz"):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            d = json.load(fh)
        rows.append({"symbol": d.get("symbol"), "cik": d["cik"], "accession": d["accession"], "filed": d.get("filed"),
                     "accepted_et": d.get("accepted_et"), "timing": d.get("timing"),
                     "exhibits": ",".join(x["type"] for x in d["exhibits"]),
                     "chars": sum(len(x["text"]) for x in d["exhibits"])})
    df = pd.DataFrame(rows)
    if len(df):
        df.to_parquet(equity_dir(root) / "exchange" / "USA" / "sec_earnings_docs.parquet", index=False)
    return df


def latest(root: Path, symbol: str, n: int = 1, max_chars: int = 20000) -> list[dict]:
    """The n most recent stored releases for a symbol, text trimmed to max_chars each."""
    from country_data.filings.sec import ticker_ciks
    cik = ticker_ciks(root).get(symbol.upper().replace("-", ".")) or ticker_ciks(root).get(symbol.upper())
    if not cik:
        return []
    files = sorted((raw_dir(root) / cik).glob("*.json.gz"))
    docs = []
    for f in files:
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            docs.append(json.load(fh))
    docs.sort(key=lambda d: d.get("filed") or "", reverse=True)
    out = []
    for d in docs[:n]:
        text = "\n\n".join(f"[{x['type']}]\n{x['text']}" for x in d["exhibits"])
        out.append({"filed": d.get("filed"), "accepted_et": d.get("accepted_et"), "timing": d.get("timing"),
                    "event_day": d.get("event_day"), "accession": d["accession"],
                    "text": text[:max_chars] + (" ... [truncated]" if len(text) > max_chars else "")})
    return out
