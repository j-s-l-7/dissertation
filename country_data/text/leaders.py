"""Current leaders per country, from the CIA's "World Leaders" directory (Chiefs of State and Cabinet Members of
Foreign Governments; US government work, public domain). Names as of now only: no history (user, 2026-12-07).

Each country page carries the CIA's own `date_updated`; it is kept, because the directory is revised irregularly.
The directory covers foreign governments only, so the United States is not in it. Each run also stores a dated
copy, so names seen on a past date stay on record.

Earlier this module read heads of state and government with start and end dates from Wikidata; that history was
dropped on 2026-12-07 (Wikipedia-family sources are not used) and set aside in data/excluded/.
"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

URL = "https://www.cia.gov/resources/world-leaders/page-data/foreign-governments/{}/page-data.json"
UA = {"User-Agent": "Mozilla/5.0 (country-data research pipeline)"}
LICENCE = "CIA World Leaders: US government work, public domain"
# CIA page names; the first that answers is used (unverified alternatives are tried in order)
SLUGS = {"GBR": ["united-kingdom"], "KOR": ["korea-south", "south-korea"], "TUR": ["turkey-turkiye", "turkey"],
         "HKG": ["hong-kong"], "ARE": ["united-arab-emirates"], "SAU": ["saudi-arabia"], "ZAF": ["south-africa"],
         "NZL": ["new-zealand"], "VNM": ["vietnam", "viet-nam"], "RUS": ["russia"], "IRN": ["iran"],
         "CZE": ["czechia"], "USA": []}


def _slugs(iso3: str, name: str) -> list[str]:
    return SLUGS.get(iso3, [name.lower().replace(" ", "-")])


def fetch_leaders(retrieved_at: str, countries: dict[str, str] | None = None, log=print) -> pd.DataFrame:
    """countries: ISO3 -> English name (default: every market in the store)."""
    if countries is None:
        from country_data.core.catalogue import load_countries
        countries = {c.iso3: c.name for c in load_countries() if not c.reference}
    rows, missing = [], []
    s = requests.Session()
    s.headers.update(UA)
    for iso3, name in countries.items():
        page = None
        for slug in _slugs(iso3, name):
            try:
                r = s.get(URL.format(slug), timeout=(20, 120))
            except requests.RequestException:
                time.sleep(5)
                continue
            if r.ok and r.headers.get("content-type", "").startswith("application/json"):
                page = r.json()["result"]["data"]["page"]
                break
            time.sleep(0.5)
        if page is None:
            missing.append(iso3)
            continue
        for i, l in enumerate(page.get("leaders") or []):
            rows.append({"country_iso3": iso3, "order": i, "title": (l.get("title") or "").strip(),
                         "person": (l.get("name") or "").strip(), "cia_country": page.get("country"),
                         "cia_updated": (page.get("date_updated") or "")[:10] or None})
        time.sleep(0.5)
    if missing:
        log(f"leaders: no CIA page for {missing}")
    df = pd.DataFrame(rows)
    df["source"], df["licence"], df["retrieved_at"] = "cia_world_leaders", LICENCE, retrieved_at
    return df


def store_leaders(root: Path, df: pd.DataFrame) -> Path:
    """Latest copy plus a dated copy."""
    d = Path(root) / "curated" / "events"
    d.mkdir(parents=True, exist_ok=True)
    df.to_parquet(d / f"leaders_current_{df['retrieved_at'].iloc[0][:10]}.parquet", index=False)
    df.to_parquet(d / "leaders_current.parquet", index=False)
    return d / "leaders_current.parquet"
