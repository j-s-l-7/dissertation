"""How complete each country's data is, what is still to come, and how long that will take.

Three components per country, each counted in its own unit:
  series     the catalogue's country series (config/series.toml + config/series_universe.toml)
  companies  company price histories of each stock market (company universe; India from the Scraper lake)
  filings    filing documents: SEC 6-K reports of foreign issuers (by issuer country), SEC earnings 8-K texts (USA),
             ESEF annual reports (European markets)

Every item is in one state:
  stored       on disk
  running      not stored yet, and a job running now will reach it (time estimate from that job)
  waiting      not stored yet, and no running job covers it: the next scheduled run, or no job at all
  unavailable  the source answered without data (kept out of the completion share, shown separately)

Time estimates use the jobs running now: their position in their own queue and the pace measured since they
started (series runs: queue position from the metadata each stored series gets; downloads: files written since
the job started). An estimate is the time until the job reaches the country's last pending item.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
import tomllib
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from country_data.filings.esef import ISO2_TO_3
from country_data.core import paths

STALE_DAYS = {"D": 10, "M": 95, "Q": 280, "Y": 800}  # as the fetch flags it (__main__.MAX_STALE_DAYS)
WEEKLY_SOURCES = {"chicagofed", "cot"}  # weekly data in daily layers, published 3-5 days after the week: 14 days
# a failure that means "the source has no such series" rather than "try again"
NO_DATA = re.compile(r"no rows|no data|nodata|not found|\b404\b|no fetcher|inputs not stored|no timezone|"
                     r"possibly delisted|invalid", re.I)
ESEF_COUNTRIES = tuple(ISO2_TO_3)  # the countries bulk esef downloads
DAILY_HOUR, WEEKLY_DOW, WEEKLY_HOUR = 6, 6, 7  # supervisor: daily from 06:00; company prices Sundays from 07:00


# ---------------------------------------------------------------- running jobs

def running_jobs() -> list[dict]:
    """country_data processes running now: pid, start (epoch seconds) and the arguments after `country_data`."""
    try:
        out = subprocess.run(["ps", "-axo", "pid=,lstart=,command="], capture_output=True, text=True,
                             timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    jobs = []
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+(\w{3}\s+\w{3}\s+\d+\s+[\d:]{8}\s+\d{4})\s+(.*)", line)
        if not m or "-m country_data" not in m.group(3):
            continue
        try:
            args = shlex.split(m.group(3))
        except ValueError:
            args = m.group(3).split()
        if "python" not in Path(args[0]).name.lower():  # caffeinate / shell wrappers repeat the command line
            continue
        rest = args[args.index("country_data") + 1:] if "country_data" in args else []
        while rest[:1] == ["--data-dir"]:
            rest = rest[2:]
        start = datetime.strptime(" ".join(m.group(2).split()), "%a %b %d %H:%M:%S %Y").timestamp()
        jobs.append({"pid": int(m.group(1)), "start": start, "args": rest})
    return jobs


def _opt(args: list[str], name: str) -> list[str]:
    """Values after --name up to the next option."""
    if name not in args:
        return []
    out = []
    for a in args[args.index(name) + 1:]:
        if a.startswith("--"):
            break
        out.append(a)
    return out


def _next(hour: int, weekday: int | None = None) -> datetime:
    now = datetime.now()
    t = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    while t <= now or (weekday is not None and t.weekday() != weekday):
        t += timedelta(days=1)
    return t


def _supervised() -> bool:
    try:
        return subprocess.run(["pgrep", "-f", "scripts/ops/supervis[e].sh"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- series

def _manifest_failures(root: Path) -> dict[str, str]:
    """Latest outcome per series code over all fetch manifests: the error text if the latest attempt failed."""
    last: dict[str, str | None] = {}
    for p in sorted((root / "manifests").glob("*.json")):  # names start with the run's timestamp
        try:
            run = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        for s in run.get("series", []) if isinstance(run.get("series"), list) else []:
            if isinstance(s, dict) and s.get("code"):
                last[s["code"]] = None
        for f in run.get("failures", []) if isinstance(run.get("failures"), list) else []:
            if isinstance(f, dict) and f.get("code"):
                last[f["code"]] = str(f.get("error", ""))
    return {k: v for k, v in last.items() if v is not None}


def series_status(root: Path, jobs: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    from country_data.core.catalogue import load_countries, load_series, plan, plan_layers
    from country_data.core.store import Store
    catalogue = load_series()
    countries = load_countries()
    meta = Store(root).series_table()
    got = {r.code: r for r in meta.itertuples(index=False)} if len(meta) else {}
    fails = _manifest_failures(root)
    today = pd.Timestamp(date.today())

    # active fetch runs: queue position and pace
    eta: dict[str, float] = {}  # code -> seconds until a running job reaches it
    job_rows = []
    now = time.time()
    for j in jobs:
        a = j["args"]
        if a[:1] != ["fetch"]:
            continue
        layers, only = _opt(a, "--layer"), set(_opt(a, "--country")) or None
        if not layers and _opt(a, "--stage"):
            todo = plan(int(_opt(a, "--stage")[0]), catalogue, countries, only)
        else:
            todo = plan_layers(layers, catalogue, countries, only)
        start = pd.Timestamp(j["start"], unit="s", tz="UTC")
        done = [i for i, s in enumerate(todo) if s.code in got
                and pd.Timestamp(got[s.code].retrieved_at) >= start]
        pos = max(done) if done else -1
        elapsed = max(now - j["start"], 1.0)
        rate = (pos + 1) / elapsed if pos >= 0 else None
        for i, s in enumerate(todo[pos + 1:], start=pos + 1):
            if rate:
                eta[s.code] = min(eta.get(s.code, float("inf")), (i - pos) / rate)
            else:
                eta.setdefault(s.code, float("nan"))
        job_rows.append({"component": "series", "pid": j["pid"], "job": "fetch " + ",".join(layers or a[1:3]),
                         "started": datetime.fromtimestamp(j["start"]).isoformat(timespec="minutes"),
                         "done": pos + 1, "total": len(todo), "per_min": rate * 60 if rate else None,
                         "eta_s": (len(todo) - pos - 1) / rate if rate else None})

    out: dict[str, dict] = {}
    for s in catalogue:
        c = out.setdefault(s.country_iso3, {"stored": 0, "behind": 0, "running": 0, "waiting": 0, "unavailable": 0,
                                             "eta_s": None, "unknown_eta": False})
        r = got.get(s.code)
        if r is not None:
            c["stored"] += 1
            last = pd.Timestamp(r.last_date) if isinstance(r.last_date, str) and r.last_date else None
            limit = 14 if s.source in WEEKLY_SOURCES else STALE_DAYS.get(r.freq, 800)
            if last is not None and (today - last).days > limit:
                c["behind"] += 1
        elif s.code in eta:
            c["running"] += 1
            e = eta[s.code]
            if e != e:  # NaN: the job has not stored anything yet
                c["unknown_eta"] = True
            else:
                c["eta_s"] = max(c["eta_s"] or 0.0, e)
        elif s.code in fails and NO_DATA.search(fails[s.code]):
            c["unavailable"] += 1
        else:
            c["waiting"] += 1
    return out, job_rows


# ---------------------------------------------------------------- companies

def company_status(root: Path, jobs: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    from country_data.equity.prices import EXCHANGES, _safe, equity_dir, missing_path
    d = equity_dir(root)
    frames = []
    for name in ("company.parquet", "india_companies.parquet", "eod_companies.parquet"):  # eod: exchange-built markets
        p = d / name
        if p.exists():
            frames.append(pd.read_parquet(p, columns=["symbol", "iso3"]))
    uni = pd.concat(frames, ignore_index=True).drop_duplicates("symbol") if frames else pd.DataFrame(columns=["symbol", "iso3"])
    missing = json.loads(missing_path(root).read_text()) if missing_path(root).exists() else {}
    today = date.today()
    files: dict[str, dict[str, float]] = {}
    for iso3 in uni["iso3"].unique():
        folder = d / "prices" / iso3
        files[iso3] = ({e.name[:-8]: e.stat().st_mtime for e in os.scandir(folder) if e.name.endswith(".parquet")}
                       if folder.exists() else {})

    # one active price run at a time (Yahoo); markets in its order, pace from files written since it started
    run = next((j for j in jobs if j["args"][:2] == ["equity", "prices"]), None)
    eta_market: dict[str, float] = {}
    job_rows = []
    if run:
        order = _opt(run["args"], "--country") or list(EXCHANGES)
        written = sum(1 for f in files.values() for t in f.values() if t >= run["start"])
        elapsed = max(time.time() - run["start"], 1.0)
        rate = written / elapsed if written else None
        cum, left_total = 0, 0
        for iso3 in order:
            syms = uni.loc[uni["iso3"] == iso3, "symbol"]
            f = files.get(iso3, {})
            left = sum(1 for s in syms if (t := f.get(_safe(s))) is None or datetime.fromtimestamp(t).date() < today)
            left -= sum(1 for s in syms if missing.get(s, {}).get("date") == today.isoformat() and _safe(s) not in f)
            cum += max(left, 0)
            left_total += max(left, 0)
            eta_market[iso3] = cum / rate if rate else float("nan")
        job_rows.append({"component": "companies", "pid": run["pid"], "job": "equity prices (Yahoo)",
                         "started": datetime.fromtimestamp(run["start"]).isoformat(timespec="minutes"),
                         "done": written, "total": written + left_total, "per_min": rate * 60 if rate else None,
                         "eta_s": left_total / rate if rate else None})

    out: dict[str, dict] = {}
    for iso3, g in uni.groupby("iso3"):
        f = files.get(iso3, {})
        has = g["symbol"].map(lambda s: _safe(s) in f)
        gone = (~has) & g["symbol"].isin(list(missing))
        pend = int((~has & ~gone).sum())
        covered = iso3 in eta_market
        e = eta_market.get(iso3)
        out[iso3] = {"stored": int(has.sum()), "behind": 0, "unavailable": int(gone.sum()),
                     "running": pend if covered else 0, "waiting": 0 if covered else pend,
                     "eta_s": (None if e != e else e) if covered and pend else None,
                     "unknown_eta": bool(covered and pend and e != e)}
    return out, job_rows


# ---------------------------------------------------------------- filings

_LISTING: dict[str, tuple[float, list[str]]] = {}  # folder -> (its mtime, file names): re-listed only when it changes


def _existing(folder: Path, suffix: str, since: float | None) -> tuple[set[str], int]:
    """Names ("<sub>/<name>" without suffix) of the files one level below `folder`, and how many were written since
    `since`. A folder's mtime changes when a file is added, so only folders touched since then are stat'ed."""
    names, written = set(), 0
    if not folder.exists():
        return names, written
    for sub in os.scandir(folder):
        if not sub.is_dir():
            continue
        mt = sub.stat().st_mtime
        cached = _LISTING.get(sub.path)
        if cached is None or cached[0] != mt:
            cached = (mt, [e.name for e in os.scandir(sub.path) if e.name.endswith(suffix)])
            _LISTING[sub.path] = cached
        names.update(f"{sub.name}/{n[:-len(suffix)]}" for n in cached[1])
        if since is not None and mt >= since:
            written += sum(1 for n in cached[1] if os.stat(os.path.join(sub.path, n)).st_mtime >= since)
    return names, written


def _queue_status(q: pd.DataFrame, folder: Path, suffix: str, procs: list[dict], label: str
                  ) -> tuple[pd.DataFrame, dict | None]:
    """Mark each queue row stored or pending; give pending rows their position among the pending rows (queue order),
    and turn that into seconds with the pace of the running job(s) since they started."""
    start = min(p["start"] for p in procs) if procs else None
    have, written = _existing(folder, suffix, start)
    q = q.assign(stored=q["key"].isin(have))
    pend = ~q["stored"]
    q["ahead"] = pend.cumsum().where(pend)
    if not procs:
        q["eta_s"] = float("nan")
        return q, None
    rate = written / max(time.time() - start, 1.0) if written else None
    q["eta_s"] = q["ahead"] / rate if rate else float("nan")
    left = int(pend.sum())
    return q, {"component": "filings", "pid": procs[0]["pid"], "job": label + (f" ({len(procs)} workers)" if len(procs) > 1 else ""),
               "started": datetime.fromtimestamp(start).isoformat(timespec="minutes"), "done": written,
               "total": written + left, "per_min": rate * 60 if rate else None, "eta_s": left / rate if rate else None}


def filing_status(root: Path, jobs: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    from country_data.filings import sec_earnings_docs as earnings_docs, sec_foreign_docs as foreign_docs
    from country_data.core.universe import economies
    parts, job_rows = [], []

    # SEC 6-K reports of foreign issuers, by issuer country
    try:
        q = foreign_docs.queue(root)
        q = q.assign(iso3=q["country_iso3"], key=q["cik"].astype(str) + "/" + q["accession"])[["iso3", "key"]]
        job = next((j for j in jobs if j["args"][:2] == ["exchange", "foreign-docs"]), None)
        q, row = _queue_status(q, foreign_docs.raw_dir(root), ".json.gz", [job] if job else [], "SEC 6-K reports")
        parts.append((q, job is not None))
        if row:
            job_rows.append(row)
    except (OSError, KeyError, ValueError):
        pass

    # SEC earnings 8-K texts (USA)
    try:
        ws = [j for j in jobs if j["args"][:2] == ["exchange", "earnings-docs"]]
        scope = (_opt(ws[0]["args"], "--scope") or ["universe"])[0] if ws else "all"
        q = earnings_docs.queue(root, scope=scope)
        q = q.assign(iso3="USA", key=q["cik"].astype(str) + "/" + q["accession"])[["iso3", "key"]]
        q, row = _queue_status(q, earnings_docs.raw_dir(root), ".json.gz", ws, "SEC earnings releases")
        parts.append((q, bool(ws)))
        if row:
            job_rows.append(row)
    except (OSError, KeyError, ValueError):
        pass

    # ESEF annual reports (filings.xbrl.org), by the filer's country
    try:
        d = Path(root) / "raw" / "esef"
        idx = pd.read_parquet(d / "index.parquet", columns=["id", "country", "json_url"])
        idx = idx[idx["country"].isin(ESEF_COUNTRIES) & idx["json_url"].notna()]
        iso = {e["iso2"]: e["iso3"] for e in economies()}
        q = pd.DataFrame({"iso3": idx["country"].map(iso), "key": idx["country"].astype(str) + "/" + idx["id"].astype(str)})
        job = next((j for j in jobs if j["args"][:1] == ["bulk"] and "esef" in j["args"]), None)
        q, row = _queue_status(q, d / "json", ".json", [job] if job else [], "ESEF annual reports")
        parts.append((q, job is not None))
        if row:
            job_rows.append(row)
    except (OSError, KeyError, ValueError):
        pass

    out: dict[str, dict] = {}
    for q, active in parts:
        for iso3, g in q.groupby("iso3"):
            c = out.setdefault(iso3, {"stored": 0, "behind": 0, "running": 0, "waiting": 0, "unavailable": 0,
                                      "eta_s": None, "unknown_eta": False})
            pend = int((~g["stored"]).sum())
            c["stored"] += int(g["stored"].sum())
            if active and pend:
                c["running"] += pend
                e = g["eta_s"].max()
                if e != e:
                    c["unknown_eta"] = True
                else:
                    c["eta_s"] = max(c["eta_s"] or 0.0, float(e))
            else:
                c["waiting"] += pend
    return out, job_rows


# ---------------------------------------------------------------- all countries

def compute(root: Path) -> dict:
    from country_data.core.catalogue import load_countries
    from country_data.equity.prices import EXCHANGES
    from country_data.core.taxonomy import economy_facts, regions
    root = Path(root)
    jobs = running_jobs()
    series, j1 = series_status(root, jobs)
    companies, j2 = company_status(root, jobs)
    filings, j3 = filing_status(root, jobs)
    supervised = _supervised()
    schedule = {
        "series": {"label": "next daily refresh", "at": _next(DAILY_HOUR).isoformat(timespec="minutes")} if supervised
        else {"label": "no scheduled run (supervisor not running)", "at": None},
        "companies": {"label": "next weekly company refresh", "at": _next(WEEKLY_HOUR, WEEKLY_DOW).isoformat(timespec="minutes")}
        if supervised else {"label": "no scheduled run (supervisor not running)", "at": None},
        "filings": {"label": "no job running (filing downloads are started by hand)", "at": None},
    }
    top50 = {c["iso3"] for c in tomllib.loads((paths.CONFIG / "countries.toml")
                                              .read_text())["country"]}
    from country_data.core.universe import markets
    top50 |= {m["iso3"] for m in markets()}
    facts, reg = economy_facts(), regions()
    rows = []
    for c in load_countries():
        x = c.iso3
        comp = companies.get(x)
        no_source = comp is None and x in top50 and x not in ("WLD", "EMU") and x not in EXCHANGES and x != "IND"
        rows.append({"iso3": x, "name": c.name, "coverage": facts.get(x, {}).get("coverage", "Reference / aggregate"),
                     "income": facts.get(x, {}).get("income", ""), "region": reg.get(x, {}).get("region", "Unassigned"),
                     "series": series.get(x), "companies": comp, "companies_no_source": no_source,
                     "filings": filings.get(x)})
    return {"as_of": datetime.now().isoformat(timespec="seconds"), "jobs": j1 + j2 + j3, "schedule": schedule,
            "countries": rows}
