"""India before 2010: NSE cash-market daily files (bhavcopies) from NSE's first equity session in November 1994,
for the years the Scraper lake does not hold (its NSE files start 2010-01-01).

  python -m country_data india-history download     raw daily files -> data/raw/nse_bhav/<year>/ (resumable)
  python -m country_data india-history status

One client, one host, a pause between requests. 404 = no session that day (holiday), remembered in missing.json.
HTTP 401/403/429 or a bot-check page stops the run: it is never worked around.

The build step (prices per symbol, splits and bonuses adjusted from NSE's own previous-close field, spliced under the
lake's 2010+ files and checked against them on the first half of 2010) comes once the files are in.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import requests

URL = "https://nsearchives.nseindia.com/content/historical/EQUITIES/{d:%Y}/{mon}/cm{d:%d}{mon}{d:%Y}bhav.csv.zip"
FIRST = date(1994, 11, 3)   # NSE capital-market segment opened in November 1994
LAST = date(2010, 6, 30)    # six months of overlap with the lake (2010+) for the check
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
UA = {"User-Agent": "Mozilla/5.0 (country-data research pipeline)"}
PAUSE = 0.7


class Blocked(Exception):
    pass


def raw_dir(root: Path) -> Path:
    return root / "raw" / "nse_bhav"


def path_for(root: Path, d: date) -> Path:
    return raw_dir(root) / f"{d:%Y}" / f"cm{d:%d}{MON[d.month - 1]}{d:%Y}bhav.csv.zip"


def days(first: date = FIRST, last: date = LAST):
    d = first
    while d <= last:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def _missing(root: Path) -> set[str]:
    p = raw_dir(root) / "missing.json"
    return set(json.loads(p.read_text())) if p.exists() else set()


def download(root: Path, first: date = FIRST, last: date = LAST, log=print) -> dict:
    missing, s = _missing(root), requests.Session()
    s.headers.update(UA)
    got = gone = errors = 0
    todo = [d for d in days(first, last) if not path_for(root, d).exists() and d.isoformat() not in missing]
    log(f"NSE daily files {first}..{last}: {len(todo)} to fetch")
    for i, d in enumerate(todo, 1):
        url = URL.format(d=d, mon=MON[d.month - 1])
        for attempt in range(1, 6):
            try:
                r = s.get(url, timeout=(20, 120))
            except requests.RequestException as e:
                if attempt == 5:
                    errors += 1
                    log(f"  {d}: {type(e).__name__}, skipped for now")
                time.sleep(5 * attempt)
                continue
            if r.status_code in (401, 403, 429) or (b"<html" in r.content[:200].lower() and r.status_code == 200):
                raise Blocked(f"NSE answered HTTP {r.status_code} on {d}; stopped (not worked around)")
            if r.status_code == 404:
                missing.add(d.isoformat())
                gone += 1
            elif r.status_code >= 500:
                time.sleep(5 * attempt)
                continue
            elif r.ok and r.content[:2] == b"PK":
                p = path_for(root, d)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(r.content)
                got += 1
            break
        if i % 100 == 0 or i == len(todo):
            (raw_dir(root) / "missing.json").write_text(json.dumps(sorted(missing)))
            log(f"  {i}/{len(todo)}: {got} files, {gone} non-session days, {errors} errors (last {d})")
        time.sleep(PAUSE)
    (raw_dir(root) / "missing.json").write_text(json.dumps(sorted(missing)))
    return {"files": got, "non_session": gone, "errors": errors}


def status(root: Path) -> dict:
    files = sorted(raw_dir(root).glob("*/cm*bhav.csv.zip"))
    all_days = list(days())
    missing = _missing(root)
    return {"files": len(files), "non_session_days": len(missing),
            "left": len(all_days) - len(files) - len(missing),
            "first": files[0].name if files else None, "last": files[-1].name if files else None}
