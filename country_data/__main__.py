"""CLI.

  python -m country_data rank                          country priority list
  python -m country_data fetch --stage 1 [--top 3]     one stage (or --layer fx_official, or --country USA GBR)
  python -m country_data text politics --country USA   dated text layers: politics | geography | geofacts | leaders
  python -m country_data run-all --parallel 18         every scraper at once, one process per job
  python -m country_data status                        what is stored
  python -m country_data serve                         viewer API on http://127.0.0.1:8000/api
  python -m country_data equity universe [--country JPN]   company list per market (Yahoo screener)
  python -m country_data equity prices [--country JPN]     full daily price history per company (resumable)
  python -m country_data equity status                     companies and price files per market
  python -m country_data equity sectors                    sector and industry per company (Yahoo screener)
  python -m country_data equity classify                   security type, listing type, size (offline rules)
  python -m country_data equity delisted                   delisted companies from exchange files (survivorship)
  python -m country_data equity build                      company stats, monthly panels, country x sector, coverage
  python -m country_data verify [--workers 6] [--external] data checks in parallel local processes (no Yahoo calls)
  python -m country_data exchange b3 [--years 1986 2026]  Brazil B3 daily files, all stocks incl. delisted
  python -m country_data exchange twse                    Taiwan TWSE all-stock daily files from 2004, delisted list
  python -m country_data exchange baostock --workers 3    China A-shares from 1990 incl. delisted (BaoStock)
  python -m country_data exchange sec                     US filers, delistings and financial facts (SEC EDGAR)
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pandas as pd

from country_data.sources import derived
from country_data.equity import prices as equity
from country_data.text import leaders as events, wikipedia as text
from country_data.core.catalogue import LAYERS, STAGES, load_countries, load_series, plan, plan_layers, ranked
from country_data.sources import FETCHERS
from country_data.core.store import Store, now_utc
from country_data.core import paths

# A series is flagged for a look when it is short, stale or has impossible values, per frequency.
MIN_OBS = {"D": 250, "M": 24, "Q": 12, "Y": 5}
MAX_STALE_DAYS = {"D": 10, "M": 95, "Q": 280, "Y": 800}  # BIS quarterly data lag about two quarters
DEFAULT_DATA = paths.DATA


def cmd_rank(_args) -> None:
    """Print the country priority list from config/countries.toml (score = relevance x speed to data)."""
    rows = [(i + 1, c.iso3, c.name, c.relevance, c.time_to_data, c.score, c.access)
            for i, c in enumerate(ranked(load_countries()))]
    print(pd.DataFrame(rows, columns=["rank", "iso3", "country", "relevance", "time_to_data", "score",
                                      "access"]).to_string(index=False))


def cmd_fetch(args) -> int:
    """Fetch one stage, or the named layers, for all or some countries; store each series and write a run manifest."""
    countries = load_countries()
    only = set(args.country) if args.country else (
        {c.iso3 for c in ranked(countries)[: args.top]} if args.top else None)
    catalogue = load_series()
    by_code = {s.code: s for s in catalogue}
    todo = (plan_layers(args.layer, catalogue, countries, only) if args.layer
            else plan(args.stage, catalogue, countries, only))
    label = ",".join(args.layer) if args.layer else f"stage{args.stage}"
    store = Store(args.data_dir)
    store.migrate_meta()
    run = {"run_id": f"{pd.Timestamp.now():%Y%m%d-%H%M%S}-{label}-{uuid.uuid4().hex[:6]}", "selection": label,
           "countries": sorted(only) if only else "all", "started_at": now_utc(), "series": [], "failures": []}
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
                  f"[{q['source_name'][:40]}]{flag}", flush=True)
        except Exception as e:  # one bad series must not stop the run
            run["failures"].append({"code": s.code, "source_code": s.source_code, "error": str(e)[:200]})
            print(f"{s.code:18} FAILED: {str(e)[:100]}", flush=True)
    if not args.layer and args.stage == 6:
        _leaders(args.data_dir, run)
    run["finished_at"] = now_utc()
    print(f"\n{len(run['series'])} stored, {len(run['failures'])} failed. "
          f"Manifest: {store.write_manifest(run)}")
    return 1 if run["failures"] and not run["series"] else 0


def _leaders(root: Path, run: dict) -> None:
    try:
        df = events.fetch_leaders(now_utc())
        path = events.store_leaders(root, df)
        run.setdefault("series", []).append({"code": "events.leaders", "n_obs": len(df)})
        print(f"leaders (CIA World Leaders, names as of now): {len(df)} rows, "
              f"{df['country_iso3'].nunique()} countries -> {path}")
    except Exception as e:
        run.setdefault("failures", []).append({"code": "events.leaders", "error": str(e)[:200]})
        print(f"leaders timeline FAILED: {str(e)[:100]}")


def cmd_text(args) -> int:
    """Dated text layers: current leaders (CIA World Leaders); Wikipedia politics and geography (set aside since 7 Dec)."""
    run, ok, bad = {"series": [], "failures": []}, 0, 0
    if args.kind == "leaders":
        _leaders(args.data_dir, run)
    elif args.kind == "geofacts":
        df = text.geo_facts()
        print(f"geo facts: {len(df)} countries -> {text.save(args.data_dir, 'geo_facts', df)}")
        ok = 1
    else:
        kinds = ["geography", "politics"] if args.kind == "wikipedia" else [args.kind]
        for kind in kinds:
            fn = text.politics if kind == "politics" else text.geography
            for iso in args.country or list(text.NAMES):
                try:
                    df = fn(iso)
                    text.save(args.data_dir, f"{kind}_{iso}", df)
                    print(f"{kind} {iso}: {len(df)} snapshots, {int(df['n_words'].sum()) if len(df) else 0} words",
                          flush=True)
                    ok += 1
                except Exception as e:
                    print(f"{kind} {iso} FAILED: {str(e)[:100]}", flush=True)
                    bad += 1
    ok += len(run["series"])
    bad += len(run["failures"])
    print(f"\n{ok} stored, {bad} failed.")
    return 1 if bad and not ok else 0


def _jobs(countries_text: list[str]) -> tuple[list[tuple[str, list[str]]], list[tuple[str, list[str]]]]:
    """Scraper jobs. All Yahoo layers run in one job: one Yahoo client at a time (three parallel clients were
    throttled to 'NoneType' failures on every series, 6-9 Dec 2026); every other job talks to a different host.
    Derived spreads (credit) and carry (fx_carry, all derived from the rates layer) run after their inputs."""
    yahoo_groups = [["indices_broad", "fx", "etf_country", "commodities", "indices_sector"]]
    yahoo = {l for g in yahoo_groups for l in g}
    phase1 = [(f"yahoo-{'+'.join(g)}", ["fetch", "--layer", *g]) for g in yahoo_groups]
    after = ("credit", "fx_carry")
    phase1 += [(layer, ["fetch", "--layer", layer]) for layer in LAYERS if layer not in yahoo and layer not in after]
    # No Wikipedia text or Wikidata facts (user, 2026-12-07: not a reliable source). Leaders (Wikidata) stay until a
    # primary leader-tenure source replaces them, because the scorecard's politics rule reads them.
    phase1 += [("leaders", ["text", "leaders"])]
    return phase1, [(layer, ["fetch", "--layer", layer]) for layer in after]


def cmd_run_all(args) -> int:
    """The daily refresh: every fetch job at once, one process per layer group, then the store is consolidated."""
    store = Store(args.data_dir)
    store.migrate_meta()
    log_dir = Path(args.data_dir) / "logs" / f"{pd.Timestamp.now():%Y%m%d-%H%M%S}"
    log_dir.mkdir(parents=True, exist_ok=True)
    phase1, phase2 = _jobs(list(text.NAMES))
    if getattr(args, "no_wikipedia", False):
        phase1 = [j for j in phase1 if j[0] not in ("geofacts", "leaders")]
    results = []
    for phase, jobs in (("phase 1", phase1), ("phase 2", phase2)):
        print(f"{phase}: {len(jobs)} scrapers, up to {args.parallel} at once (logs: {log_dir})", flush=True)
        pending, running = list(jobs), {}
        while pending or running:
            while pending and len(running) < args.parallel:
                name, cmd = pending.pop(0)
                fh = open(log_dir / f"{name}.log", "w")
                proc = subprocess.Popen([sys.executable, "-m", "country_data", "--data-dir", str(args.data_dir), *cmd],
                                        stdout=fh, stderr=subprocess.STDOUT, cwd=paths.REPO)
                running[name] = (proc, fh, time.monotonic())
            for name, (proc, fh, t0) in list(running.items()):
                if proc.poll() is not None:
                    fh.close()
                    tail = [l for l in (log_dir / f"{name}.log").read_text().splitlines() if "stored," in l]
                    results.append((name, proc.returncode, round(time.monotonic() - t0), tail[-1] if tail else "?"))
                    print(f"  done {name:38} exit {proc.returncode}  {results[-1][2]:>4}s  {results[-1][3][:60]}",
                          flush=True)
                    del running[name]
            time.sleep(0.5)
    store.consolidate()
    failed = [r for r in results if r[1] != 0]
    print(f"\n{len(results)} scrapers finished, {len(failed)} exited non-zero. Logs: {log_dir}")
    return 1 if failed else 0


def cmd_status(args) -> None:
    """Print what is stored: series per layer, with first and last dates."""
    t = Store(args.data_dir).series_table()
    if t.empty:
        print("nothing stored yet")
        return
    print(f"{len(t)} series, {int(t.n_obs.sum())} observations\n")
    print(t.groupby("layer").agg(series=("code", "count"), countries=("country_iso3", "nunique"),
                                 first=("first_date", "min"), last=("last_date", "max")).to_string())
    tdir = Path(args.data_dir) / "curated" / "text"
    if tdir.exists():
        files = sorted(tdir.glob("*.parquet"))
        print(f"\ntext/profile files: {len(files)} ({', '.join(sorted({f.stem.split('_')[0] for f in files}))})")


def cmd_serve(args) -> None:
    """Viewer API on 127.0.0.1 (local only). The Next.js frontend in ../frontend talks to it."""
    import os
    import uvicorn
    os.environ["COUNTRY_DATA_DIR"] = str(Path(args.data_dir).resolve())
    print(f"Viewer API: http://127.0.0.1:{args.port}/api  (frontend: cd frontend && npm run dev)")
    uvicorn.run("country_data.app.api:app", host="127.0.0.1", port=args.port, log_level="warning")


def _equity_workers(args, countries: list[str]) -> int:
    """Split the remaining countries into balanced groups and start one detached process per group. Each
    process restarts itself 20 minutes after a throttle stop and exits when its countries are done."""
    left = equity.remaining(args.data_dir, equity.load_universe(args.data_dir)).to_dict()
    left = {c: k for c, k in left.items() if c in countries and k}
    if not left:
        print("nothing left to fetch today")
        return 0
    py, log_dir = sys.executable, Path(args.data_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    for i, group in enumerate(equity.partition(left, args.workers), 1):
        cmd = (f"cd {paths.REPO} && until {py} -m country_data equity prices "
               f"--country {' '.join(group)} --batch {args.batch} --pause {args.pause}; do sleep 1200; done")
        log = log_dir / f"equity-prices-w{i}.log"
        with open(log, "a") as fh:
            fh.write(f"--- worker {i} start {pd.Timestamp.now():%Y-%m-%d %H:%M}: {group} ---\n")
            subprocess.Popen(["/bin/zsh", "-c", cmd], stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        print(f"worker {i}: {sum(left[c] for c in group):6d} symbols  {' '.join(group)}  -> {log}")
    return 0


def cmd_equity(args) -> int:
    """Company data: universe (who is listed), prices, status, sectors, classify, delisted, build (summary tables), characteristics."""
    countries = args.country or list(equity.EXCHANGES)
    # India has no Yahoo exchange here but is a market for the steps that read stored prices (Scraper lake)
    lake_ok = args.action in ("build", "characteristics", "status")
    unknown = [c for c in countries if c not in equity.EXCHANGES and not (lake_ok and c == "IND")]
    if unknown:
        print(f"no Yahoo exchanges configured for {unknown} (India comes from the Scraper lake)")
        return 2
    if args.action == "universe":
        u = equity.build_universe(args.data_dir, countries, log=lambda m: print(m, flush=True))
        print(f"\n{len(u)} companies in {u['iso3'].nunique()} markets "
              f"({int(u['reports_in_foreign_ccy'].sum())} report in a foreign currency)")
    elif args.action == "prices" and args.workers > 1:
        return _equity_workers(args, countries)
    elif args.action == "prices":
        universe = equity.fetch_order(args.data_dir, equity.load_universe(args.data_dir))
        run = equity.fetch_prices(args.data_dir, universe, countries,
                                  batch=args.batch, pause=args.pause, force=args.force,
                                  log=lambda m: print(m, flush=True))
        print(f"\n{run['stored']} stored ({run['rows']} rows), {run['skipped_fresh']} already fresh today, "
              f"{len(run['missing'])} missing. Manifest: {run['run_id']}")
        if run["stopped"]:
            print(f"STOPPED: {run['stopped']}. Re-run later; fetched symbols are skipped.")
            return 1
    elif args.action == "sectors":
        from country_data.equity import classify
        df = classify.fetch_sectors(args.data_dir, log=lambda m: print(m, flush=True))
        print(f"\n{len(df)} companies with a sector and industry")
    elif args.action == "classify":
        from country_data.equity import classify
        c = classify.classify(args.data_dir)
        print(classify.summary(c).to_string(index=False))
        print(f"\ntotal {len(c)}; primary common stock "
              f"{int(((c.listing_type == 'primary') & (c.security_type == 'Common')).sum())}")
    elif args.action == "delisted":
        from country_data.equity import delisted
        log = lambda m: print(m, flush=True)
        delisted.check(args.data_dir, log=log)
        df = delisted.build(args.data_dir, log=log)
        print(f"\n{len(df)} delisted companies from exchange sources ({int(df['adjusted'].sum())} adjusted)")
    elif args.action == "characteristics":
        from country_data.equity import characteristics
        out = characteristics.build(args.data_dir, args.country, log=lambda m: print(m, flush=True))
        print(f"\n{out['latest']:,} companies with characteristics, {out['portfolio_rows']:,} portfolio rows")
    elif args.action == "build":
        from country_data.equity import summaries as equity_build
        from country_data.quality import jumps, verify
        log = lambda m: print(m, flush=True)  # noqa: E731
        if not args.country:
            jumps.run(args.data_dir, log=log)  # judge every price jump and correct the proven errors first
        out = equity_build.build(args.data_dir, args.country, log=log)
        verify.check_prices(args.data_dir, log=log)
        print(f"\n{out['stats']} company stats, {out['country_sector_rows']} country x sector x month rows")
        print(out["coverage"].to_string(index=False))
    else:
        print(equity.status(args.data_dir).to_string(index=False))
    return 0


def cmd_exchange(args) -> int:
    """Exchanges' and regulators' own files: B3, TWSE, BaoStock, FinMind, SEC (filers, facts, 8-K, 6-K, 13F, insiders), short selling, Taiwan margin and XBRL reports."""
    from country_data.equity import exchanges
    log = lambda m: print(m, flush=True)  # noqa: E731
    if args.source == "b3":
        first, last = (args.years + [None])[:2] if args.years else (1986, None)
        out = exchanges.b3_run(args.data_dir, first, last, log=log)
        print(f"\nB3 listing: {len(out):,} tickers, {int((~out['traded_recently']).sum()):,} no longer trading")
    elif args.source == "sec":
        from country_data.filings import sec
        sec.run(args.data_dir, workers=args.workers, log=log)
    elif args.source == "sec-8k":
        from country_data.filings import sec
        sec.write_8k(args.data_dir, workers=args.workers, log=log)
    elif args.source == "sec-foreign":
        from country_data.filings import sec
        sec.write_foreign(args.data_dir, workers=args.workers, log=log)
    elif args.source == "foreign-docs":
        from country_data.filings import sec_foreign_docs as foreign_docs
        foreign_docs.run(args.data_dir, since=args.since, limit=args.limit, log=log, worker=args.worker,
                         workers=args.workers, rate=args.rate or foreign_docs.RATE)
    elif args.source == "sec-13f":
        from country_data.filings import sec_13f as sec13f
        sec13f.build(args.data_dir, log=log, workers=1)  # one worker: INFOTABLE files are large
        try:  # let a running viewer API pick up the new holdings
            import requests
            requests.post("http://127.0.0.1:8000/api/reload", timeout=30)
        except Exception:
            pass
    elif args.source == "twse-margin":
        from country_data.equity import twse_margin
        twse_margin.build(args.data_dir, log=log)
    elif args.source == "twse-xbrl":
        from country_data.filings import twse_xbrl  # Taiwan XBRL financial reports (bulk twse_xbrl zips) -> facts per quarter
        twse_xbrl.run(args.data_dir, workers=args.workers, log=log)
    elif args.source == "earnings-docs":
        from country_data.filings import sec_earnings_docs as earnings_docs
        earnings_docs.run(args.data_dir, since=args.since, limit=args.limit, worker=args.worker,
                          workers=args.workers, log=log, scope=args.scope)
        if args.worker == 0:
            earnings_docs.index(args.data_dir)
    elif args.source == "short":
        from country_data.equity import short_selling as shortdata
        shortdata.run(args.data_dir, log=log)
    elif args.source == "insider":
        from country_data.filings import sec_insider as insider
        insider.run(args.data_dir, log=log)
    elif args.source == "baostock":
        exchanges.baostock_run(args.data_dir, workers=args.workers, everything=args.everything, log=log)
    elif args.source == "baostock-fin":
        exchanges.baostock_financials(args.data_dir, workers=args.workers, log=log)
    elif args.source == "finmind-delisted":
        exchanges.finmind_delisted(args.data_dir, log=log)
    elif args.source == "twse":
        n = (exchanges.twse_parallel(args.data_dir, workers=args.workers, log=log) if args.workers > 1
             else exchanges.twse_run(args.data_dir, log=log))
        print(f"TWSE: {n} days fetched")
    return 0


def cmd_verify(args) -> int:
    """Cross-check prices, indices, FX and series between sources (local processes; --external adds one paced outside check)."""
    from country_data.quality import verify
    s = verify.run(args.data_dir, workers=args.workers, external=args.external, log=lambda m: print(m, flush=True))
    with pd.option_context("display.width", 200, "display.max_colwidth", 70):
        print(s.drop(columns="as_of").to_string(index=False))
    return 0


def cmd_jumps(args) -> int:
    """Judge every suspicious price jump (real move or data error), find the likely reason, correct the proven errors."""
    from country_data.quality import jump_reasons, jumps
    log = lambda m: print(m, flush=True)  # noqa: E731
    if args.announcements:  # only the texts behind the reasons found so far, and the reasons again with their titles
        jump_reasons.fetch_announcements(args.data_dir, log=log)
        jumps.refresh_reasons(args.data_dir, log=log)
    else:
        jumps.run(args.data_dir, log=log)
    return 0


def cmd_scorecard(args) -> int:
    """Build the country scorecard and its backtest against later equity returns."""
    from country_data.research import scorecard
    out = scorecard.run(args.data_dir, log=lambda m: print(m, flush=True))
    print(out["backtest"].round(3).to_string(index=False))
    return 0


def cmd_compounders(args) -> int:
    """Build the US and India consistent-compounder company metrics from annual figures."""
    from country_data.research import compounders
    log = lambda m: print(m, flush=True)
    compounders.run(args.data_dir, log=log)
    compounders.run_india(args.data_dir, log=log)
    return 0


def cmd_fsds(args) -> int:
    """Read the SEC Financial Statement Data Sets into annual face-statement figures."""
    from country_data.filings import sec_fsds as fsds
    fsds.run(args.data_dir, log=lambda m: print(m, flush=True))
    return 0


def cmd_esef(args) -> int:
    """Parse European annual reports (ESEF), link them to listed companies, write the figures table."""
    from country_data.filings import esef
    esef.run(args.data_dir, full=args.full, log=lambda m: print(m, flush=True))
    return 0


def cmd_atlas(args) -> int:
    """Rebuild the store-wide atlas the chat reads first (data/curated/atlas/atlas.md)."""
    from country_data.app import knowledge
    knowledge.build_atlas(args.data_dir, log=lambda m: print(m, flush=True))
    return 0


def cmd_regimes(args) -> int:
    """Fit volatility, fat-tail and two-state regime models to each benchmark index."""
    from country_data.research import regimes
    regimes.run(args.data_dir, log=lambda m: print(m, flush=True))
    return 0


def cmd_dyads(args) -> int:
    """Country-pair history: download the raw files, then build the pair-year table."""
    from country_data.research import dyads
    log = lambda m: print(m, flush=True)
    (dyads.download if args.action == "download" else dyads.build)(args.data_dir, log=log)
    return 0


def cmd_ml(args) -> int:
    """The pre-registered model ladder: canaries (leakage checks), run, evaluate, combine."""
    from country_data.models import ladder as ml_models
    log = lambda m: print(m, flush=True)
    if args.action == "canaries":
        return 0 if ml_models.canaries(args.data_dir, log=log) else 1
    if args.action == "evaluate":
        ml_models.reevaluate(args.data_dir, args.resume, log=log)
        return 0
    if args.action == "combine":  # amendment 8: follow-up variants evaluated with a base run's models
        ml_models.combine(args.data_dir, args.base, args.resume, log=log)
        return 0
    ml_models.run(args.data_dir, args.models, tuple(args.years) if args.years else None, args.threads, args.markets,
                  log=log, resume=args.resume)
    return 0


def cmd_ml_panel(args) -> int:
    """Build the model training panel: one row per company and month."""
    from country_data.models import panel as ml_panel
    ml_panel.build(args.data_dir, args.country, log=lambda m: print(m, flush=True))
    return 0


def cmd_eod(args) -> int:
    """End-of-day company prices from exchanges with no other source: download, then build."""
    from country_data.equity import exchange_eod
    log = lambda m: print(m, flush=True)  # noqa: E731
    if args.action == "download":
        for m in args.markets:
            exchange_eod.DOWNLOAD[m](args.data_dir, log=log)
    else:
        if "nasdaq" in args.markets:  # a second source, not a company universe: a table for cross-checks
            exchange_eod.nasdaq_table(args.data_dir)
        rest = [m for m in args.markets if m != "nasdaq"]
        if rest:
            exchange_eod.build(args.data_dir, rest, log=log)
    return 0


def cmd_india(args) -> int:
    """Load India's companies, prices and fundamentals from the Scraper lake snapshot."""
    from country_data.equity import india_lake
    india_lake.run(args.data_dir, args.snapshot, log=lambda m: print(m, flush=True))
    return 0


def cmd_bulk(args) -> int:
    """Download publishers' whole files, or run a macro-investing build, for each named job."""
    from country_data.bulk import downloads as bulkfetch
    bulkfetch.run(args.data_dir, args.jobs, log=lambda m: print(m, flush=True))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="country_data")
    p.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rank")
    f = sub.add_parser("fetch")
    what = f.add_mutually_exclusive_group(required=True)
    what.add_argument("--stage", type=int, choices=sorted(STAGES))
    what.add_argument("--layer", nargs="+", choices=LAYERS)
    g = f.add_mutually_exclusive_group()
    g.add_argument("--top", type=int, help="top-N countries by priority score")
    g.add_argument("--country", nargs="+", help="ISO3 codes, e.g. USA GBR")
    t = sub.add_parser("text")
    t.add_argument("kind", choices=["politics", "geography", "wikipedia", "geofacts", "leaders"])
    t.add_argument("--country", nargs="+")
    r = sub.add_parser("run-all")
    r.add_argument("--parallel", type=int, default=18)
    r.add_argument("--no-wikipedia", action="store_true", help="skip the Wikidata leader and geography jobs")
    sub.add_parser("status")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8000)
    e = sub.add_parser("equity")
    e.add_argument("action", choices=["universe", "prices", "status", "sectors", "classify", "delisted", "build",
                                        "characteristics"])
    e.add_argument("--country", nargs="+")
    e.add_argument("--batch", type=int, default=50)
    e.add_argument("--pause", type=float, default=2.0, help="seconds between batches")
    e.add_argument("--force", action="store_true", help="refetch symbols already fetched today")
    e.add_argument("--workers", type=int, default=1, help="prices: detached parallel processes (by country)")
    v = sub.add_parser("verify")
    v.add_argument("--workers", type=int, default=6)
    v.add_argument("--external", action="store_true", help="also compare Taiwan against TWSE files (paced)")
    jp = sub.add_parser("jumps")
    jp.add_argument("--announcements", action="store_true", help="fetch the SEC announcements behind the reasons (about 500, paced)")
    sub.add_parser("scorecard")
    sub.add_parser("compounders")
    sub.add_parser("fsds")
    x = sub.add_parser("esef")
    x.add_argument("--full", action="store_true", help="read every stored report again, not only the new ones")
    sub.add_parser("atlas")
    sub.add_parser("regimes")
    ih = sub.add_parser("india-history", help="NSE daily files 1994-2010 (before the Scraper lake's 2010 start)")
    ih.add_argument("action", choices=["download", "build", "splice", "status"])
    un = sub.add_parser("universe", help="top-50 markets: probe Yahoo candidates, then build their catalogue rows")
    un.add_argument("action", choices=["probe", "build", "economies"])
    dy = sub.add_parser("dyads")
    dy.add_argument("action", choices=["download", "build"])
    ml = sub.add_parser("ml")
    ml.add_argument("action", choices=["canaries", "run", "evaluate", "combine"])
    ml.add_argument("--models", nargs="+", choices=["zero", "ols3", "enet", "lgbm", "mlp", "avg",
                                                     "lgbm_huber", "enet_stock", "lgbm_stock"])
    ml.add_argument("--base", help="combine: the base run whose registered models the follow-up run is compared with")
    ml.add_argument("--years", nargs=2, type=int, metavar=("FIRST", "LAST"))
    ml.add_argument("--markets", nargs="+")
    ml.add_argument("--threads", type=int, default=3)
    ml.add_argument("--resume", help="run id to continue (keeps its finished test years)")
    mp = sub.add_parser("ml-panel")
    mp.add_argument("--country", nargs="+")
    eod = sub.add_parser("eod", help="exchange end-of-day company prices for markets without another source")
    eod.add_argument("action", choices=["download", "build"])
    eod.add_argument("markets", nargs="+", choices=["moex", "pse", "tsetmc", "bvl", "nasdaq", "ngx"])
    ind = sub.add_parser("india")
    ind.add_argument("--snapshot", help="lake snapshot folder (default: the latest under ~/Ideation-data/snapshots)")
    b = sub.add_parser("bulk")
    b.add_argument("jobs", nargs="+", help="sec_insider bis_fin cboe_vol finra_short sfc_short benchmarks uncertainty")
    x = sub.add_parser("exchange")
    x.add_argument("source", choices=["b3", "twse", "baostock", "baostock-fin", "sec", "finmind-delisted", "sec-8k", "insider",
                                         "short", "earnings-docs", "twse-margin", "twse-xbrl", "sec-13f", "sec-foreign",
                                         "foreign-docs"])
    x.add_argument("--since", help="earnings-docs: only filings on or after this date (YYYY-MM-DD)")
    x.add_argument("--limit", type=int, help="earnings-docs: stop after this many new filings")
    x.add_argument("--scope", choices=["universe", "all"], default="universe",
                   help="earnings-docs: today's listed companies, or every filer incl. delisted/merged")
    x.add_argument("--worker", type=int, default=0, help="earnings-docs, foreign-docs: this worker's index (0..workers-1)")
    x.add_argument("--rate", type=float, help="foreign-docs: requests a second shared by all its workers (default 1.5)")
    x.add_argument("--everything", action="store_true", help="baostock: also stocks Yahoo already covers")
    x.add_argument("--workers", type=int, help="baostock sessions / twse ranges / sec parse processes (default 3); "
                                               "foreign-docs: number of workers sharing the queue (default 1)")
    x.add_argument("--years", nargs="+", type=int, help="first [last] year")
    args = p.parse_args(argv)
    if args.cmd == "exchange" and args.workers is None:
        args.workers = 1 if args.source == "foreign-docs" else 3
    handlers = {"rank": cmd_rank, "fetch": cmd_fetch, "text": cmd_text, "run-all": cmd_run_all,
                "status": cmd_status, "serve": cmd_serve, "equity": cmd_equity,
                "verify": cmd_verify, "jumps": cmd_jumps, "exchange": cmd_exchange, "bulk": cmd_bulk,
                "scorecard": cmd_scorecard, "compounders": cmd_compounders,
                "fsds": cmd_fsds, "esef": cmd_esef,
                "atlas": cmd_atlas, "india": cmd_india, "eod": cmd_eod,
                "ml-panel": cmd_ml_panel, "ml": cmd_ml,
                "dyads": cmd_dyads, "regimes": cmd_regimes, "universe": cmd_universe, "india-history": cmd_india_history}
    return handlers[args.cmd](args) or 0


def cmd_india_history(args) -> None:
    """India 1994-2010: download NSE daily files, build them, then splice them under the lake's prices."""
    from country_data.equity import india_history as ih
    log = lambda m: print(m, flush=True)  # noqa: E731
    if args.action == "download":
        print(ih.download(args.data_dir, log=log))
    elif args.action == "build":
        ih.build(args.data_dir, log=log)
    elif args.action == "splice":
        ih.splice(args.data_dir, log=log)
    print(ih.status(args.data_dir))


def cmd_universe(args) -> None:
    """Coverage: probe Yahoo candidates, write the economies list, regenerate config/series_universe.toml."""
    from country_data.core import universe
    if args.action == "probe":
        universe.probe()
    if args.action == "economies":  # the macro tier's country list; build then adds its rows
        universe.write_economies()
    universe.build()


if __name__ == "__main__":
    sys.exit(main())
