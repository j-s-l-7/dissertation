"""Dated text and profile layers: political environment over time, geography, location facts.

Politics: the lead section of "Politics of <country>" on Wikipedia as it stood on 1 January of each
snapshot year (revision id kept), so a model at date D can only read text written before D.
Geography: the current lead of "Geography of <country>" (slow-moving, so one snapshot is enough).
Geo facts: capital, coordinates, great-circle distance to New Delhi and landlocked flag from Wikidata.
Each country is written to its own file, so these scrapers can run in parallel.
"""
from __future__ import annotations

import math
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import pandas as pd
import requests

from country_data.core.store import now_utc

API = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "country-data-research-pipeline/0.1 (personal research; python-requests)"}
WIKI_LICENCE = "Wikipedia text: CC BY-SA 4.0 (attribute, share alike); revision id and URL kept"
SNAPSHOT_YEARS = list(range(2006, 2027, 2))  # 1 January of even years; a dated "latest" snapshot is added
NAMES = {  # iso3 -> (politics article, geography article)
    "USA": ("Politics of the United States", "Geography of the United States"),
    "GBR": ("Politics of the United Kingdom", "Geography of the United Kingdom"),
    "FRA": ("Politics of France", "Geography of France"),
    "DEU": ("Politics of Germany", "Geography of Germany"),
    "NLD": ("Politics of the Netherlands", "Geography of the Netherlands"),
    "ITA": ("Politics of Italy", "Geography of Italy"),
    "EMU": ("Politics of the European Union", "Geography of Europe"),
    "JPN": ("Politics of Japan", "Geography of Japan"),
    "CHE": ("Politics of Switzerland", "Geography of Switzerland"),
    "HKG": ("Politics of Hong Kong", "Geography of Hong Kong"),
    "CHN": ("Politics of China", "Geography of China"),
    "CAN": ("Politics of Canada", "Geography of Canada"),
    "IRL": ("Politics of the Republic of Ireland", "Geography of Ireland"),
    "TWN": ("Politics of Taiwan", "Geography of Taiwan"),
    "BRA": ("Politics of Brazil", "Geography of Brazil"),
    "AUS": ("Politics of Australia", "Geography of Australia"),
    "KOR": ("Politics of South Korea", "Geography of South Korea"),
    "MEX": ("Politics of Mexico", "Geography of Mexico"),
    "IDN": ("Politics of Indonesia", "Geography of Indonesia"),
    "SGP": ("Politics of Singapore", "Geography of Singapore"),
    "SWE": ("Politics of Sweden", "Geography of Sweden"),
    "ISR": ("Politics of Israel", "Geography of Israel"),
    "ZAF": ("Politics of South Africa", "Geography of South Africa"),
    "SAU": ("Politics of Saudi Arabia", "Geography of Saudi Arabia"),
    "ARE": ("Politics of the United Arab Emirates", "Geography of the United Arab Emirates"),
    "VNM": ("Politics of Vietnam", "Geography of Vietnam"),
    "IND": ("Politics of India", "Geography of India"),
}
_last = 0.0


class _Text(HTMLParser):
    """Visible paragraph text from parsed article HTML, dropping references, tables and styles."""
    SKIP = {"table", "style", "script", "figure"}

    def __init__(self):
        super().__init__()
        self.depth, self.out, self.in_p, self.sup_stack = 0, [], 0, []

    def handle_starttag(self, tag, attrs):
        if tag == "sup":  # citation markers are <sup class="reference">; keep real superscripts (km²)
            ref = "reference" in (dict(attrs).get("class") or "")
            self.sup_stack.append(ref)
            self.depth += ref
        elif tag in self.SKIP:
            self.depth += 1
        elif tag == "p":
            self.in_p += 1

    def handle_endtag(self, tag):
        if tag == "sup":
            if self.sup_stack and self.sup_stack.pop():
                self.depth -= 1
        elif tag in self.SKIP and self.depth:
            self.depth -= 1
        elif tag == "p" and self.in_p:
            self.in_p -= 1
            self.out.append("\n")

    def handle_data(self, data):
        if not self.depth and self.in_p:
            self.out.append(data)


def _api(params: dict, attempts: int = 6) -> dict:
    """One request per ~1.2 s, and back off on 429 (Wikipedia rate-limits parallel anonymous clients;
    run the text scrapers as a single job)."""
    global _last
    for i in range(attempts):
        wait = 1.2 - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        r = requests.get(API, params={**params, "format": "json", "formatversion": 2}, headers=HEADERS, timeout=60)
        if r.status_code == 429 and i < attempts - 1:
            time.sleep(float(r.headers.get("Retry-After") or 0) or 5 * 2 ** i)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("unreachable")


def _revision_at(title: str, iso_ts: str | None) -> dict | None:
    p = {"action": "query", "prop": "revisions", "titles": title, "rvlimit": 1, "rvprop": "ids|timestamp",
         "redirects": 1}
    if iso_ts:
        p.update(rvstart=iso_ts, rvdir="older")
    page = _api(p)["query"]["pages"][0]
    revs = page.get("revisions") or []
    return {"title": page.get("title", title), **revs[0]} if revs else None


def _lead_text(revid: int) -> str:
    html = _api({"action": "parse", "oldid": revid, "prop": "text", "section": 0})["parse"]["text"]
    t = _Text()
    t.feed(html)
    text = re.sub(r"\[\d+\]|\[citation needed\]|\[note \d+\]", "", "".join(t.out))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def politics(iso3: str) -> pd.DataFrame:
    title = NAMES[iso3][0]
    rows = []
    for y in SNAPSHOT_YEARS:
        rev = _revision_at(title, f"{y}-01-01T00:00:00Z")
        if not rev or rev["revid"] in {r["revid"] for r in rows}:
            continue
        rows.append({"country_iso3": iso3, "kind": "politics", "asof": f"{y}-01-01", "title": rev["title"],
                     "revid": rev["revid"], "rev_timestamp": rev["timestamp"],
                     "url": f"https://en.wikipedia.org/w/index.php?oldid={rev['revid']}",
                     "text": _lead_text(rev["revid"])})
    # a final "latest" snapshot dated today
    rev = _revision_at(title, None)
    if rev and rev["revid"] not in {r["revid"] for r in rows}:
        rows.append({"country_iso3": iso3, "kind": "politics", "asof": now_utc()[:10], "title": rev["title"],
                     "revid": rev["revid"], "rev_timestamp": rev["timestamp"],
                     "url": f"https://en.wikipedia.org/w/index.php?oldid={rev['revid']}",
                     "text": _lead_text(rev["revid"])})
    return _finish(rows)


def geography(iso3: str) -> pd.DataFrame:
    rev = _revision_at(NAMES[iso3][1], None)
    rows = [] if not rev else [{
        "country_iso3": iso3, "kind": "geography", "asof": now_utc()[:10], "title": rev["title"],
        "revid": rev["revid"], "rev_timestamp": rev["timestamp"],
        "url": f"https://en.wikipedia.org/w/index.php?oldid={rev['revid']}", "text": _lead_text(rev["revid"])}]
    return _finish(rows)


def _finish(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if len(df):
        df["licence"], df["retrieved_at"] = WIKI_LICENCE, now_utc()
        df["n_words"] = df["text"].str.split().str.len()
    return df


GEO_QIDS = {"USA": "Q30", "GBR": "Q145", "FRA": "Q142", "DEU": "Q183", "NLD": "Q55", "ITA": "Q38", "CHE": "Q39",
            "JPN": "Q17", "HKG": "Q8646", "CHN": "Q148", "CAN": "Q16", "IRL": "Q27", "TWN": "Q865", "BRA": "Q155",
            "AUS": "Q408", "KOR": "Q884", "MEX": "Q96", "IDN": "Q252", "SGP": "Q334", "SWE": "Q34", "ISR": "Q801",
            "ZAF": "Q258", "SAU": "Q851", "ARE": "Q878", "VNM": "Q881", "IND": "Q668"}
NEW_DELHI = (28.6139, 77.2090)
GEO_QUERY = """
SELECT ?iso ?capitalLabel ?coord ?landlocked WHERE {
  VALUES (?c ?iso) { %s }
  OPTIONAL { ?c wdt:P36 ?capital . ?capital wdt:P625 ?coord . }
  BIND(EXISTS { ?c wdt:P31 wd:Q123480 } AS ?landlocked)
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def geo_facts() -> pd.DataFrame:
    values = " ".join(f'(wd:{q} "{iso}")' for iso, q in GEO_QIDS.items())
    r = requests.get("https://query.wikidata.org/sparql", params={"query": GEO_QUERY % values, "format": "json"},
                     headers={**HEADERS, "Accept": "application/sparql-results+json"}, timeout=120)
    r.raise_for_status()
    rows = {}
    for b in r.json()["results"]["bindings"]:
        iso = b["iso"]["value"]
        m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", b.get("coord", {}).get("value", ""))
        if not m or iso in rows:  # first capital with coordinates wins
            continue
        lat, lon = float(m.group(2)), float(m.group(1))
        rows[iso] = {"country_iso3": iso, "capital": b.get("capitalLabel", {}).get("value"), "lat": lat, "lon": lon,
                     "km_to_new_delhi": round(_km((lat, lon), NEW_DELHI)),
                     "landlocked": b.get("landlocked", {}).get("value") == "true"}
    df = pd.DataFrame(list(rows.values())).sort_values("km_to_new_delhi")
    df["source"], df["licence"], df["retrieved_at"] = "wikidata", "CC0", now_utc()
    return df


def save(root: Path, name: str, df: pd.DataFrame) -> Path:
    p = Path(root) / "curated" / "text" / f"{name}.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=False)
    return p
