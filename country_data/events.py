"""Dated political events: heads of government and heads of state per country, from Wikidata (CC0).

These are records with start/end dates, so a model can see only what was true on a given date
(no look-ahead). Wikidata is crowd-edited: statements dated after your own verified knowledge, and
rows with no start date, should be checked before use.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import requests

QIDS = {"USA": "Q30", "GBR": "Q145", "FRA": "Q142", "DEU": "Q183", "NLD": "Q55", "ITA": "Q38", "CHE": "Q39",
        "JPN": "Q17", "HKG": "Q8646", "CHN": "Q148", "CAN": "Q16", "IRL": "Q27", "TWN": "Q865", "BRA": "Q155",
        "AUS": "Q408", "KOR": "Q884", "MEX": "Q96", "IDN": "Q252", "SGP": "Q334", "IND": "Q668"}
QUERY = """
SELECT ?iso ?role ?person ?personLabel ?start ?end WHERE {
  VALUES (?country ?iso) { %s }
  { ?country p:P6 ?st . ?st ps:P6 ?person . BIND("head_of_government" AS ?role) }
  UNION
  { ?country p:P35 ?st . ?st ps:P35 ?person . BIND("head_of_state" AS ?role) }
  OPTIONAL { ?st pq:P580 ?start }
  OPTIONAL { ?st pq:P582 ?end }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""
LICENCE = "Wikidata: CC0 (public domain dedication)"


def fetch_leaders(retrieved_at: str) -> pd.DataFrame:
    values = " ".join(f'(wd:{q} "{iso}")' for iso, q in QIDS.items())
    r = requests.get("https://query.wikidata.org/sparql", params={"query": QUERY % values, "format": "json"},
                     headers={"User-Agent": "country-data-research-pipeline/0.1", "Accept": "application/sparql-results+json"},
                     timeout=120)
    r.raise_for_status()
    rows = []
    for b in r.json()["results"]["bindings"]:
        g = lambda k: b.get(k, {}).get("value")
        rows.append({"country_iso3": g("iso"), "role": g("role"), "person": g("personLabel"),
                     "person_qid": g("person").rsplit("/", 1)[-1], "start": (g("start") or "")[:10] or None,
                     "end": (g("end") or "")[:10] or None})
    df = pd.DataFrame(rows).drop_duplicates()
    df["source"], df["licence"], df["retrieved_at"] = "wikidata", LICENCE, retrieved_at
    return df.sort_values(["country_iso3", "role", "start"], na_position="first").reset_index(drop=True)


def store_leaders(root: Path, df: pd.DataFrame) -> Path:
    """Latest copy plus a dated vintage, so a later edit on Wikidata never silently rewrites history."""
    d = Path(root) / "curated" / "events"
    d.mkdir(parents=True, exist_ok=True)
    df.to_parquet(d / f"leaders_{df['retrieved_at'].iloc[0][:10]}.parquet", index=False)
    df.to_parquet(d / "leaders.parquet", index=False)
    return d / "leaders.parquet"
