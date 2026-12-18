"""Fetch only the series Nishkarsh prints, straight from their publishers, into the store: what the weekly job does on
a fresh machine (GitHub Actions), where the full database is not available.

Each series is fetched by the same fetcher the daily refresh uses. Time-outs, connection errors, 429 and 5xx answers
are retried with back-off; any other refusal (403, 404, a captcha page) is never retried and never worked around: the
series is reported and the publishing gate then holds it back. The CFTC positions come from the CFTC's yearly files,
which `bulk cot` downloads, so that step runs first when a row needs them.
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import urlparse

import requests

from country_data.core import paths
from country_data.core.catalogue import load_series
from country_data.core.store import Store, now_utc
from country_data.sources import FETCHERS

BACKOFF = (10, 30, 90)       # seconds before the 2nd, 3rd and 4th tries of a transient failure


def needed(cfg: dict) -> list[str]:
    """Every series code the configured rows print or divide by, in config order."""
    return list(dict.fromkeys(c for rc in cfg.get("row", []) for c in (rc["code"], rc.get("divide")) if c))


def transient(e: Exception) -> bool:
    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
        return True
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return e.response.status_code == 429 or e.response.status_code >= 500
    return False


def reason(e: Exception) -> str:
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return f"HTTP {e.response.status_code} from {urlparse(e.response.url).netloc}"
    return f"{type(e).__name__}: {str(e)[:160]}"


def fetch(codes: list[str], root: Path = paths.DATA, log=print, sleep=time.sleep) -> dict[str, str]:
    """{code: "ok" or why it failed}, after writing each fetched series to the store under `root`."""
    catalogue = {s.code: s for s in load_series()}
    out = {c: "not in the catalogue" for c in codes if c not in catalogue}
    specs = [catalogue[c] for c in codes if c in catalogue]
    if any(s.source == "cot" for s in specs):
        from country_data.bulk.macro_builds import cot
        try:
            cot(root, log=log)
        except Exception as e:                       # the COT rows then fail below and are held back
            log(f"CFTC files: {reason(e)}")
    store = Store(root)
    for s in specs:
        fetcher = FETCHERS.get(s.source)
        if fetcher is None:
            out[s.code] = f"no fetcher for source {s.source}"
            continue
        for attempt in range(len(BACKOFF) + 1):
            try:
                q = store.write(s, fetcher(s.source_code, kind=s.kind), retrieved_at=now_utc())
                out[s.code] = "ok"
                log(f"{s.code:24} ok      {q['n_obs']:>6} rows to {q['last_date']}")
                break
            except Exception as e:
                if attempt < len(BACKOFF) and transient(e):
                    sleep(BACKOFF[attempt])
                    continue
                out[s.code] = reason(e)
                log(f"{s.code:24} FAILED  {out[s.code]}")
                break
    return out
