# How the parts fit together

This page explains how the code is organised and the rules it follows, in plain words. For *where* a
specific thing is, use [CODEMAP.md](CODEMAP.md) (generated from the code). For *what* data there is and how
complete it is, use the [README](../README.md).

Contents: [1. The big picture](#1-the-big-picture) · [2. The ten folders and who may use whom](#2-the-ten-folders-and-who-may-use-whom) ·
[3. The life of a series, a company and a report](#3-the-life-of-a-series-a-company-and-a-report) ·
[4. Rules the code follows](#4-rules-the-code-follows) · [5. How to add a new data source](#5-how-to-add-a-new-data-source) ·
[6. What runs by itself](#6-what-runs-by-itself) · [7. Tests and maps](#7-tests-and-maps)

---

## 1. The big picture

```
  publishers on the internet (central banks, statistics offices, exchanges, regulators)
        │
        │  country_data/sources/   one small request per series (fetch, run-all)
        │  country_data/bulk/      whole files: SEC data sets, BIS/IMF bulk, ESEF reports, Taiwan zips
        │  country_data/equity/    company price files (Yahoo, exchanges)
        ▼
  data/raw/<source>/          files exactly as received (downloads write a temporary file, then rename it)
        │
        │  parsers and builders: equity/, filings/, research/, bulk/macro_builds.py
        ▼
  data/curated/               tidy tables: one parquet file per series, per company, per quarter of reports
        │
        │  country_data/app/api.py  (FastAPI, http://127.0.0.1:8000/api, this laptop only)
        ▼
  frontend/  (Next.js)        the viewer at http://localhost:3000
```

Everything runs on this laptop. Nothing is uploaded except the code and documents to GitHub; the `data/`
folder never leaves the machine.

## 2. The ten folders and who may use whom

The package `country_data/` is split by job. Read the list from the bottom up: a folder may use the folders
below it, never the reverse.

| Layer | Folder | Its job | May use |
|---|---|---|---|
| 6 | `app/` | the web API, the company browser, the chat | everything below |
| 5 | `quality/`, `research/`, `models/` | checks; country-level research; pre-registered models | 1-4 |
| 4 | `filings/`, `text/` | company reports; dated text | 1-3 |
| 3 | `equity/` | company universe, prices and tables | 1-2 |
| 2 | `sources/`, `bulk/` | getting data: per-series fetchers; whole-file downloads | 1 |
| 1 | `core/` | paths, the store, the catalogue, the coverage universe, the taxonomy, readers | nothing |

The command line, `country_data/__main__.py`, sits on top and may call any folder.

**Known exceptions, kept on purpose and listed so they surprise no one.** Each borrows one helper from a
higher folder. Most import it inside the function that needs it; the two marked *(top of file)* import it when
the file loads, which is safe because the helper's file never imports back:

- `core/universe.py` reads the publishers' bulk files through `sources/official.py` and `sources/national.py`,
  so a catalogue row is written only for a series the source really has.
- `sources/national.py` asks `bulk/downloads.py` to fetch the uncertainty and long-run history files when they
  are missing; `sources/official.py` reuses the resumable-download helper in `equity/exchanges.py`.
- `bulk/downloads.py` runs downloads whose parsers live in `filings/` (SEC, ESEF, Taiwan), because they are bulk
  files.
- `equity/delisted.py` uses the return-matching check in `quality/verify.py`; `equity/exchange_eod.py` reuses the
  request pacer `Throttle` of `filings/sec_earnings_docs.py` *(top of file)*.
- `research/regimes.py` reads benchmark codes from `app/knowledge.py`; `models/ladder.py` uses the Newey-West
  t-statistic of `research/scorecard.py` *(top of file)*.

## 3. The life of a series, a company and a report

**A country series** (for example `IND.IMF.CPI`, India's consumer prices from the IMF):

1. A row in `config/series.toml` (or the generated `config/series_universe.toml`) names its code, country,
   source, the source's own code, unit and kind.
2. `core/catalogue.py` reads the rows and orders them into stages; `core/taxonomy.py` gives each one a
   domain › category › subcategory (a test fails if a row has none).
3. `python -m country_data fetch` (or the daily `run-all`) calls the source's fetcher, listed in
   `sources/__init__.py` (`FETCHERS`), which returns dates and values.
4. `core/store.py` writes `data/curated/obs/<layer>/<code>.parquet` and the series' metadata and quality record,
   and the run writes a manifest in `data/manifests/` (stored, revised, failed).
5. `app/api.py` serves it; the viewer draws it.

**A company** (for example Infosys):

1. `equity/prices.py` builds the list of listed companies per market (Yahoo's screener); exchanges' own files
   (`equity/exchanges.py`, `equity/exchange_eod.py`) and India's lake (`equity/india_lake.py`) add or replace
   markets; `equity/delisted.py` adds companies that stopped trading.
2. Daily prices land in `data/curated/equity/prices/<ISO3>/<symbol>.parquet`. Always read them with
   `equity/prices.py: read_prices()`, which drops rows from days the market was closed.
3. `equity/classify.py` labels each company; `equity/summaries.py` builds the tables the viewer reads;
   `equity/characteristics.py` computes monthly measures from prices known at each month end.

**A company report** (for example a Taiwan quarterly report):

1. `bulk/downloads.py` downloads the publisher's files to `data/raw/<source>/`.
2. A parser in `filings/` reads them into a table of reported numbers under
   `data/curated/equity/exchange/<ISO3>/`, keeping the dates the numbers became public.
3. Where possible the company is linked to its price file (ESEF by name and LEI; SEC by CIK and ticker, and
   foreign filers to their share at home by name).

## 4. Rules the code follows

1. **One place for locations.** Folders on disk come from `core/paths.py`; no file works out the repository
   root by itself.
2. **Primary sources only.** Data comes from the publisher: a central bank, statistics office, exchange or
   regulator. No Wikipedia, no FRED, no sites that re-publish others' data. Second sources are used to check,
   not to replace.
3. **Never work around a block.** A bot check, a captcha, a login wall or a "blacklisted" answer means the
   source is skipped and the reason is recorded in `config/known_issues.toml` (entries starting `src-`).
4. **Polite speeds.** One Yahoo client at a time; the SEC at most 9.5 requests a second in total; pauses
   between requests to every other host. Each speed is written next to the code that uses it.
5. **Downloads are whole or absent.** A download is written to a temporary file and renamed when complete, so a
   crash never leaves half a file. Every job can be stopped and run again: it skips what it already has.
6. **Every value keeps its history.** The store merges new values into old ones; the manifest counts how many
   past values the source revised. Company data carries the date it became public (`available_from`), so a model
   can only see what was known at the time.
7. **Licences are recorded.** Each source's terms are in a `LICENCES` table in its `sources/` file and appear
   in every series' metadata. A source with no terms found is used only with the owner's approval, and that is
   written down too (for example ChinaBond, approved 15 Dec 2026).
8. **Problems are written down, not hidden.** A data problem found by a check gets an entry in
   `config/known_issues.toml` (what, where, effect, fix, status); the viewer's Data and sources page shows them all.
9. **Every file explains itself.** Each code file starts with a note saying what it does, what it reads, what it
   writes and which command runs it. The maps are generated from those notes.
10. **Private things stay private.** Keys and contacts live only in `config/local.toml`, which git ignores. The
    repository is public, so nothing personal goes into tracked files.

## 5. How to add a new data source

1. **Probe first.** Make one request by hand; check the publisher's terms of use and whether automated access is
   allowed. Write what you found at the top of the new fetcher.
2. **Write the fetcher** in the right `sources/` file (`official.py` for international bodies, `national.py` for
   one country's publishers, `macro.py` for macro-investing sources): a function `fetch_<name>(source_code, kind)`
   that returns a pandas Series of values indexed by date. Cache raw replies under `paths.RAW / "<name>"`.
3. **Register it** in `sources/__init__.py` (`FETCHERS`) and add its terms to that file's `LICENCES`.
4. **Add catalogue rows** to `config/series.toml`, in the right layer: `[code, country, source, source_code,
   name, unit, currency, kind]`.
5. **Give the rows a category** in `core/taxonomy.py` (the taxonomy test fails until you do).
6. **Fetch and look:** `../venv/bin/python -m country_data fetch --layer <layer>`, then open the series in the
   viewer.
7. **Cross-check** against a second source if one exists (`quality/verify.py`), and record anything odd in
   `config/known_issues.toml`.
8. **Finish:** `make test`, then `make maps` (the code map lists the new function), then commit.

## 6. What runs by itself

`scripts/ops/supervise.sh` checks every minute that the API and the viewer answer, and restarts either if it
stops. Every day from 06:00 it refreshes the BIS and IMF bulk files, the catalogue and every country series;
on Sundays from 07:00 it refreshes company prices and the tables built from them. Details and restart commands
are in the README, section 5.

## 7. Tests and maps

- `make test` runs the offline tests (no internet needed): one file per code folder in `tests/`, plus
  `tests/test_docs.py`, which fails when the maps are out of date.
- `make maps` rewrites [CODEMAP.md](CODEMAP.md), `country_data/README.md`, `scripts/README.md` and
  `config/README.md` from the code's own notes. Run it after adding, renaming or describing anything.
