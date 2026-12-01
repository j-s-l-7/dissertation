"""CLI.

  python -m country_data rank                         country priority list
  python -m country_data fetch --stage 1 [--top 1]    fetch a stage for the top-N countries (or --country USA GBR)
  python -m country_data status                       what is stored
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

import pandas as pd

from . import derived, events
from .catalogue import STAGES, load_countries, load_series, plan, ranked
from .sources import FETCHERS
from .store import Store, now_utc

# A series is flagged for a look when it is short, stale or has impossible values, per frequency.
MIN_OBS = {"D": 250, "M": 24, "Y": 5}
MAX_STALE_DAYS = {"D": 10, "M": 95, "Y": 800}
DEFAULT_DATA = Path(__file__).resolve().parent.parent / "data"


def cmd_rank(_args) -> None:
    rows = [(i + 1, c.iso3, c.name, c.relevance, c.time_to_data, c.score, c.access)
            for i, c in enumerate(ranked(load_countries()))]
    print(pd.DataFrame(rows, columns=["rank", "iso3", "country", "relevance", "time_to_data", "score",
                                      "access"]).to_string(index=False))


def cmd_fetch(args) -> int:
    countries = load_countries()
    only = set(args.country) if args.country else (
        {c.iso3 for c in ranked(countries)[: args.top]} if args.top else None)
    catalogue = load_series()
    by_code = {s.code: s for s in catalogue}
    todo = plan(args.stage, catalogue, countries, only)
    store = Store(args.data_dir)
    run = {"run_id": f"{pd.Timestamp.now():%Y%m%d-%H%M%S}-stage{args.stage}-{uuid.uuid4().hex[:6]}",
           "stage": args.stage, "stage_name": STAGES[args.stage][0], "countries": sorted(only) if only else "all",
           "started_at": now_utc(), "series": [], "failures": []}
    if not todo:
        print(f"stage {args.stage} ({STAGES[args.stage][0]}): nothing catalogued yet for this selection")
    for s in todo:
        fetch = FETCHERS.get(s.source)
        if fetch is None and s.source != "derived":
            run["failures"].append({"code": s.code, "error": f"no fetcher for source {s.source!r}"})
            continue
        try:
            values = (derived.compute(s.source_code, store, by_code) if s.source == "derived"
                      else fetch(s.source_code, kind=s.kind))
            q = store.write(s, values, retrieved_at=now_utc())
            q.update(code=s.code, source_code=s.source_code, source_name=values.attrs.get("source_name", ""))
            run["series"].append(q)
            flag = "  <-- CHECK" if (q["non_positive"] or q["n_obs"] < MIN_OBS[s.freq]
                                     or q["stale_days"] > MAX_STALE_DAYS[s.freq]) else ""
            print(f"{s.code:18} {q['n_obs']:>6} rows  {q['first_date']} .. {q['last_date']}  "
                  f"[{q['source_name'][:40]}]{flag}")
        except Exception as e:  # one bad ticker must not stop the run
            run["failures"].append({"code": s.code, "source_code": s.source_code, "error": str(e)[:200]})
            print(f"{s.code:18} FAILED: {str(e)[:100]}")
    if args.stage == 6:  # dated leader timelines sit beside the numeric WGI series
        try:
            df = events.fetch_leaders(now_utc())
            path = events.store_leaders(args.data_dir, df)
            run["events"] = {"leaders_rows": len(df), "countries": int(df["country_iso3"].nunique()),
                             "missing_start": int(df["start"].isna().sum()), "path": str(path)}
            print(f"leaders timeline: {len(df)} rows, {df['country_iso3'].nunique()} countries, "
                  f"{int(df['start'].isna().sum())} without a start date -> {path}")
        except Exception as e:
            run["failures"].append({"code": "events.leaders", "error": str(e)[:200]})
            print(f"leaders timeline FAILED: {str(e)[:100]}")
    run["finished_at"] = now_utc()
    print(f"\n{len(run['series'])} stored, {len(run['failures'])} failed. "
          f"Manifest: {store.write_manifest(run)}")
    return 1 if run["failures"] and not run["series"] else 0


def cmd_status(args) -> None:
    t = Store(args.data_dir).series_table()
    if t.empty:
        print("nothing stored yet")
        return
    cols = ["layer", "country_iso3", "code", "n_obs", "first_date", "last_date", "non_positive", "max_gap_days"]
    print(t[cols].to_string(index=False))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="country_data")
    p.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rank")
    f = sub.add_parser("fetch")
    f.add_argument("--stage", type=int, required=True, choices=sorted(STAGES))
    g = f.add_mutually_exclusive_group()
    g.add_argument("--top", type=int, help="top-N countries by priority score")
    g.add_argument("--country", nargs="+", help="ISO3 codes, e.g. USA GBR")
    sub.add_parser("status")
    args = p.parse_args(argv)
    return {"rank": cmd_rank, "fetch": cmd_fetch, "status": cmd_status}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
