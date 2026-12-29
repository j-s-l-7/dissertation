# Country, market and company database

**In one sentence:** this project downloads free, official data about the economy of every country, about
financial markets, and about listed companies and their reports; it cleans the data into tidy tables on this laptop
and shows them in a small website that runs on the laptop.

It is the data foundation for a dissertation in macroeconomics. The rule for now is **collect first, analyse later**:
no scoring or modelling until the collection is complete.

> **Status on 15 December 2026**
> - **For the research:** about **85%** complete ([how this is measured](#2-how-complete-is-it)).
> - **As a macro-investing ("macro hedge fund style") database:** **90.5%** on its scorecard.
> - **Size:** **100.7 GB** in this project's `data` folder, plus **5.0 GB** of India company documents kept
>   in a neighbouring project ([details](#1-whats-in-it-in-numbers)).

---

## Contents

0. [Start here: the two-minute tour](#0-start-here-the-two-minute-tour)
1. [What's in it, in numbers](#1-whats-in-it-in-numbers)
2. [How complete is it?](#2-how-complete-is-it)
3. [Where everything is (folder map)](#3-where-everything-is-folder-map)
4. [How data moves through the system](#4-how-data-moves-through-the-system)
5. [What runs by itself (schedule)](#5-what-runs-by-itself-schedule)
6. [Now, next, and waiting on you](#6-now-next-and-waiting-on-you)
7. [Commands to copy and paste](#7-commands-to-copy-and-paste)
8. [The data in detail](#8-the-data-in-detail)
9. [The viewer (the local website)](#9-the-viewer-the-local-website)
10. [Rules we follow](#10-rules-we-follow)
11. [Licences, caveats and known problems](#11-licences-caveats-and-known-problems)
12. [Glossary: plain words for technical terms](#12-glossary-plain-words-for-technical-terms)

---

## 0. Start here: the two-minute tour

Think of the project as a library with three floors:

| Floor | Folder | What is there | Who puts it there |
|---|---|---|---|
| Ground floor: the delivery room | `data/raw/` | Files exactly as they came from each source (zip files, CSV files, web pages) | Download jobs (`bulk`, `exchange`, `eod`) |
| First floor: the shelves | `data/curated/` | Clean, tidy tables: one file per series, one file per company | Cleaning jobs (`fetch`, `run-all`, `equity build`, the parsers) |
| Top floor: the reading room | the viewer, <http://localhost:3000> | Charts, tables, filters and a search over everything | The API (`country_data/app/api.py`) and the viewer (`frontend/`) |

- **To look at the data:** open <http://localhost:3000> while the supervisor is running (section 5).
- **To see what is complete and what is still coming:** the viewer's **Completion** tab.
- **To see every known problem in the data:** the viewer's **Data quality** tab, which reads `config/known_issues.toml`.
- **To see the plan:** `docs/DATASET_PLAN.md`.
- **To count everything again:** `../venv/bin/python scripts/reports/inventory.py` (section 1 was made with it).
- **What goes to GitHub:** only the code and the documents. The repository `j-s-l-7/dissertation` is **public**.
  The `data/` folder is never uploaded (it is listed in `.gitignore`), and Yahoo data must not be shared.

---

## 1. What's in it, in numbers

Counted on 15 December 2026 by `scripts/reports/inventory.py` (it writes `data/curated/inventory.json`).

| What | How much | From | Where it lives |
|---|---|---|---|
| **Country data series** (economy, markets, politics, geography) | **18,577** series in 38 layers, for **220** economies; **6.20 million** data points | 1791 | `data/curated/obs/<layer>/<code>.parquet` |
| **Company daily prices** | **54,079** companies in **48** stock markets; **184 million** daily price rows; delisted companies included where a source has them | 1962 (USA) | `data/curated/equity/prices/<country>/<symbol>.parquet` |
| Company monthly measures (momentum, volatility, liquidity, beta, ...) | **9.0 million** company-months | 1962 | `data/curated/equity/characteristics/` |
| **US company reports (SEC EDGAR)** | **17.8 million** reported numbers (XBRL facts); 995,055 filers; 448,388 earnings-release texts; 512,515 interim reports of foreign companies (6-K); 7.3 million insider trades; 312,839 fund-holding records (13F); annual reports of 702 foreign companies linked to their share at home | 1995 (6-K), 2003 (earnings texts), 2009 (XBRL) | `data/curated/equity/exchange/USA/`, texts in `data/raw/sec_*` |
| **European company annual reports (ESEF)** | 17,673 reports from 30 countries; 93,114 headline numbers; 3,961 companies, 2,426 of them matched to a stock | 2018 (mostly 2020 on) | `data/curated/equity/exchange/EUR/`, files in `data/raw/esef/` |
| **Taiwan company reports (XBRL)** | 115,671 reports over 55 quarters; **54.4 million** reported numbers; balance sheets add up in 115,528 of 115,533 reports | 2013 | `data/curated/equity/exchange/TWN/xbrl/` |
| **India company documents and figures** | 86,713 documents (29,441 annual reports, 24,830 earnings-call transcripts, 32,442 call presentations); 8.2 million reported numbers | 1998 | documents: `~/Scraper - Screener.in/data/documents`; index and numbers: `data/curated/text/`, `data/curated/equity/exchange/IND/` |
| Futures positions of traders (CFTC) | 530,043 market-weeks | 1986 | `data/curated/positioning/` |
| First-release ("as known then") data | 27 vintage files (US and 21 OECD economies) | 1965 | `data/curated/vintages/` |
| Relations between countries | 108,366 country-pair-years (alliances, conflicts, trade, UN votes) | 1815 | `data/curated/dyads/` |

**Size on disk** (measured with `du` on 15 December 2026):

| Part | Size | Files |
|---|---|---|
| `data/raw/` (downloads as received) | 88.4 GB | 1,018,135 |
| of which European annual reports (uncompressed JSON) | 57.4 GB | 17,629 |
| `data/curated/` (clean tables) | 11.3 GB | 149,565 |
| everything in `data/` (measured at 18:20) | **100.4 GB** | 1,168,494 |
| added later on 15 Dec: Taiwan tables, ChinaBond replies | 0.3 GB | 446 |
| India documents (outside this repository) | 5.0 GB | 86,873 |
| India source database, the Scraper's lake (outside this repository; its prices and figures are copied into `data/curated`, so not counted twice above) | 11.9 GB | 9,253 |

**Including India:** the data this project holds comes to about **105.7 GB** (100.7 + 5.0), or about **117.6 GB** if the
Scraper's database is counted as well.

---

## 2. How complete is it?

### 2.1 For the research

The yardstick is the list of essential items in `docs/DATASET_PLAN.md`, in three equal parts: country macro data,
companies (prices and reports together, as one part), and the macro-investing database. The weights are a judgement;
scoring every item equally would give a lower figure.

| Part | Before the macro-investing build (11 Dec) | Now (15 Dec) | What is still missing |
|---|---|---|---|
| Country macro data (220 economies) | ~90% | ~90% | real exchange rates outside the BIS sets, crisis dates beyond the 18 long-run countries, 2024 income groups |
| Companies: prices | ~85% | ~85% | second sources for Singapore and Korea, markets beyond the 48, the cross-check run in every market |
| Companies: reports | ~55% | **~65%** | Japan and Korea (need your keys), China (blocked at source), European matching (46%; target 80%). Taiwan was added on 15 Dec |
| Macro-investing database | ~40% | **90.5%** | see 2.2 |
| **Overall** | **~65%** | **~85%** | (90 + 75 + 90.5) ÷ 3 = 85.2, where 75 is the average of prices (85) and reports (65) |

Everything already set up for collection is stored: 99.8% of the catalogue's series (18,577 of 18,608; 1,463 more
are "unavailable at source"), every company with a price source, and every queued filing. What is missing is
collection that has not been built yet, or that needs a key or a source that refuses scripts.

About a quarter of the stored series (4,679) are **behind**: their newest value is older than usual for their
frequency (more than 10 days for daily data, 95 for monthly, 280 for quarterly, 800 for yearly). Most of these are
sources that publish late or have stopped; Data and sources › Download progress lists them per country.

### 2.2 As a macro-investing database

`scripts/reports/track_c_score.py` scores the essential macro-investing items (20 rows: rates, curves, real yields, FX and
carry, equity, commodities, volatility, credit, lending surveys, flows, leading indicators, financial conditions,
positioning, balance of payments, data vintages) for seven economies: the US, the euro area, the UK, Japan, Canada,
China and India. A cell counts only when its series is current.

| Date | Score | Note |
|---|---|---|
| before 11 Dec | 44% | the catalogue as it was |
| 12 Dec | 90.5% (118.5 of 131 cells) | after the macro-investing build |
| 15 Dec | **90.5%** (118.5 of 131 cells) | ChinaBond curve added; the US zero-coupon and inflation-linked curves count as stale because the Fed's file ends on 4 Dec (more than 10 days) |
| 15 Dec, cautious | 88.4% | counting the 3 exclusions not yet checked at source as missing |
| 16 Dec | **94.3%** (123.5 of 131 cells) | Fed curves current again; euro-area real yields and breakevens (Bundesbank linkers); UK and Japanese lending surveys; UK carry continued with the BoE 3-month OIS rate; euro-area international debt; India valuation (bottom-up) |
| 16 Dec, cautious | 92.9% | counting the 2 exclusions not yet checked at source as missing (Japan's financial conditions checked: no source) |
| 18 Dec | **95.0%** (124.5 of 131 cells) | China's lending survey: the PBoC bankers' survey from its PDF reports, 2009 Q1 to 2025 Q4 (no 2026 round published yet) |

**What still stops 100% (6.5 cells, 18 Dec):** China's and India's daily overnight rates and India's curve (sites
blocked: Shibor unreachable, FBIL captcha; 1.5); Japanese real yields (no free breakeven file found yet; 1); valuations
for the euro area, UK, Japan, Canada and China (2.5: Japan needs your decision on JPX's terms, the others a
bottom-up build from filings, see known issue `valuation-bottom-up-coverage`); India's lending survey (RBI's archive answers 403; 1); China's retail sales (NBS blocks scripts; 0.5).

**Extended score (18 Dec): 26.2% (11 of 42 cells)**, printed by `make score` under the main table and scored
separately so the 94.3% stays comparable. It counts what macro funds also use: central bank balance sheets (all 7),
official nowcasts (US GDPNow only), survey inflation and growth expectations (euro area, ECB SPF), 10-year term
premia (none yet) and OIS curves (UK short end only).

**Quality (`make quality`, 16 Dec): 84.6% overall, 88.9% for the core tier** (the 205 series the coverage score
names). Coverage says what is stored; quality says how much of it passes the checks already run. It has seven
dimensions, each a pass rate:

| Dimension | Weight | All | Core | From |
|---|---|---|---|---|
| Accuracy | 25 | 90.7% | 90.7% | cross-source checks in `verify` (OECD vs IMF, BIS vs ECB and Yahoo FX, IMF vs BIS rates, exchange files, cross-listings) |
| Point in time | 20 | 100% | 100% | data vintages stored for each of the 7 economies |
| Timeliness | 15 | 75.0% | 98.0% | last value within the staleness limit for its frequency (many World Bank and IMF annual series end years ago) |
| Price integrity | 15 | 94.7% | 94.7% | company price histories passing `verify` |
| Continuity | 10 | 90.2% | 98.5% | no gap longer than the viewer's limit for the frequency |
| Known issues | 10 | 24.1% | 24.1% | data issues in `config/known_issues.toml` (fixed 0, screened 0.5, documented 0.75, open 1); blocked-source issues count under coverage |
| Validity | 5 | 99.8% | 100% | no zero or negative values in price-like series |

The weights and thresholds are this project's proposals, not a published standard; `verify` last ran on 16 Dec.
The design is in `../reports/Macro fund database completeness and quality.md` (outside the repository).

**Licences (`make licences`, 18 Dec; register `config/licences.toml`, report `docs/LICENCES.md`):** 54.6% of macro
series are usable commercially as recorded (public domain or attribution); 40% are IMF data, whose commercial reuse
needs the IMF's permission; 2.1% are non-commercial or personal-use (JST, Cboe, Yahoo indices) and 2.2% unverified.
No company price history is cleared for commercial use: 83.6% come from Yahoo (personal use only) and the rest from
exchange sites whose terms have not been read. For research use every source is fine; for a fund, this, not
coverage, is the binding limit.

**Not in the score, because no free primary source exists:** credit default swaps, emerging-market bond indices,
overnight-index-swap curves, FX forwards and options, the MOVE index, commodity futures curves, LME stocks, MSCI
valuations, investment-grade and high-yield spreads, purchasing managers' indices, surprise indices, and fund
flows (EPFR). A professional macro fund buys these from data vendors; this database does not have them.

---

## 3. Where everything is (folder map)

**Three ways to find something:**

1. **You know the job** ("where are company prices read?"): open [`docs/CODEMAP.md`](docs/CODEMAP.md),
   section 1, *I want to ...*. Every row names the file and the function.
2. **You know the command** (`python -m country_data esef`): `docs/CODEMAP.md` section 2 lists every command
   and the file it runs.
3. **You want to walk the folders:** the tree below. Every folder of the code also has its own `README.md` (GitHub
   shows it when you open the folder), and every code file starts with a plain-language note on what it does,
   what it reads, what it writes and which command runs it.

The maps in `docs/CODEMAP.md` and the folder `README.md` files are written by `scripts/reports/codemap.py` from
the code itself, and a test fails if they fall out of date, so they always match the code.

```
dissertation/                     this repository (code and documents; on GitHub)
├── README.md                     this guide
├── Makefile                      short names for the common commands: `make help` lists them
├── pyproject.toml                the project's name, Python version and the packages it needs
├── .github/workflows/nishkarsh.yml   the weekly newsletter job on GitHub's machines (see docs/NEWSLETTER.md)
├── docs/
│   ├── CODEMAP.md                where everything is: tasks, commands, folders, files, functions (generated)
│   ├── ARCHITECTURE.md           how the parts fit together, and the rules the code follows
│   ├── DATASET_PLAN.md           the plan: what to collect, in what order, and the "dataset ready" checklists
│   └── NEWSLETTER.md             Nishkarsh: what runs each week, the owner's controls, the one-time set-up
├── config/                       settings and catalogues, all plain text (its README lists every file)
│   ├── series.toml               the catalogue: every country series, its source and its code (hand-written)
│   ├── series_universe.toml      more catalogue rows, generated by `universe build` (do not edit by hand)
│   ├── universe.toml             the 50 largest stock markets and where each one's prices come from
│   ├── countries.toml            country list, access routes and priority scores
│   ├── economies.toml            all 217 World Bank economies: region, income group (generated)
│   ├── regions.toml              UN regions (M49)
│   ├── known_issues.toml         every known data problem: what, why, effect, fix (viewer: Data and sources)
│   ├── newsletter.toml           Nishkarsh, the weekly newsletter: its sections, rows, charts and wording
│   ├── ml_prereg.toml, dl_prereg.toml   model plans registered before any fit (paused)
│   └── local.toml                private keys and contacts (never committed; you create it)
├── country_data/                 the Python package that does all the work, in eleven folders by job
│   ├── __main__.py               the command line: `python -m country_data <command>`
│   ├── core/                     foundations used by everything: paths, store, catalogue, universe, taxonomy, viewdata
│   ├── sources/                  one fetcher per publisher: official.py (BIS, ECB, OECD, IMF, World Bank),
│   │                             national.py, macro.py (macro-investing sources), yahoo.py, exchidx.py, derived.py
│   ├── bulk/                     whole-file downloads (downloads.py) and macro-investing builds (macro_builds.py)
│   ├── equity/                   company prices and tables: prices.py (Yahoo), exchanges.py, exchange_eod.py,
│   │                             india_lake.py, india_history.py, delisted.py, classify.py, summaries.py,
│   │                             characteristics.py, short_selling.py, twse_margin.py
│   ├── filings/                  company reports: sec*.py (US), esef.py (Europe), twse_xbrl.py (Taiwan), india_docs.py
│   ├── text/                     dated text: leaders.py (CIA World Leaders), wikipedia.py (set aside)
│   ├── research/                 scorecard.py, regimes.py, dyads.py (country pairs), compounders.py
│   ├── models/                   panel.py and ladder.py: the pre-registered models (paused)
│   ├── quality/                  verify.py (cross-checks between sources), completion.py (how complete)
│   ├── newsletter/               Nishkarsh: gate.py (what may be published), edition.py, charts.py, render.py
│   └── app/                      api.py (the local web API), company_browser.py, chat.py, knowledge.py
├── scripts/                      jobs around the package, in five folders (its README lists every script)
│   ├── ops/                      supervise.sh: keeps the API and viewer up, runs the daily and Sunday refreshes
│   ├── reports/                  inventory.py (counts), track_c_score.py (macro score), codemap.py (the maps),
│   │                             newsletter.py (builds a Nishkarsh issue)
│   ├── maintenance/              repairs run by hand, e.g. refetch_missed_prices.py
│   ├── chains/                   one-off download chains of 3-14 Dec (finished; kept as records)
│   └── models/                   model runs and the deep-learning tier (paused)
├── frontend/                     the viewer: a Next.js website (opened at http://localhost:3000)
├── tests/                        offline tests, one file per code folder: `make test`
├── tools/pdftext.swift           a small PDF-to-text helper (its compiled copy lives in ../tools/bin)
└── data/                         ALL the data (not on GitHub)
    ├── raw/<source>/             downloads as received
    ├── curated/
    │   ├── obs/<layer>/<code>.parquet      country series: one file each, columns code, date, value
    │   ├── meta/<code>.json                each series' source, licence, dates and quality checks
    │   ├── equity/                         companies: prices/, characteristics/, exchange/<country>/ (reports)
    │   ├── positioning/, vintages/, dyads/, text/, events/   other datasets
    │   └── inventory.json, track_c_score.json               the latest counts and score
    ├── newsletter/<Saturday>/    Nishkarsh issues: email.html, email.txt, index.html (web edition), charts/
    ├── logs/                     one log per job (the supervisor's own log is supervisor.log)
    └── manifests/                one record per run: what was stored, revised or failed
```

Python lives one level up, in `../venv` (Python 3.14). Every command below starts from the `dissertation/` folder.

**Which scripts are still used**

| Script | What it does | Status |
|---|---|---|
| `scripts/ops/supervise.sh` | keeps the API and viewer up; runs the daily and Sunday refreshes | **in use, always running** |
| `scripts/reports/inventory.py` | counts everything in the database (section 1) | in use |
| `scripts/reports/track_c_score.py` | scores the macro-investing database (section 2.2) | in use |
| `scripts/reports/codemap.py` | rewrites `docs/CODEMAP.md` and the folder READMEs from the code | in use (run after code changes) |
| `scripts/maintenance/refetch_missed_prices.py` | fetches again only the companies a weekly price run lost to Yahoo throttling | in use when needed |
| `scripts/ops/weekly_tail.sh` | finishes a Sunday refresh that a shutdown cut short | reusable |
| `scripts/ops/refresh.sh`, `scripts/ops/launchd/` | the old scheduler (needs Full Disk Access, never granted) | not used |
| `scripts/chains/*` | one-off download chains of 3-14 Dec (SEC 6-K, India history, macro tier ...) | finished; kept for the record |
| `scripts/models/*` | model runs from before the collect-first rule, and the deep-learning tier | paused; kept for the record |

---

## 4. How data moves through the system

```
 the source on the internet
        │  download job (bulk / exchange / eod), one client per website, polite speed
        ▼
 data/raw/<source>/            kept exactly as received, written whole (temporary file, then rename)
        │  cleaning job (fetch / run-all / equity build / a parser)
        ▼
 data/curated/                 tidy tables + metadata + quality checks; a manifest for every run
        │  country_data/app/api.py reads them (POST /api/reload picks up new files)
        ▼
 http://localhost:3000         the viewer: charts, filters, completion and data-quality pages
```

- **A series** (for example India's inflation) has a code like `IND.IMF.CPI`: country, source, item. Its row in
  `config/series.toml` says where to fetch it. Re-running is safe: a new value replaces the old one on the same date,
  and the manifest counts how many past values the source revised.
- **A company** has one price file. Prices come from exchange files where possible and from Yahoo otherwise
  (section 8.3).
- **A report** (filing) is downloaded as a file, then parsed into a table of reported numbers.

---

## 5. What runs by itself (schedule)

`scripts/ops/supervise.sh` is the caretaker. Every minute it checks that the API (port 8000) and the viewer
(port 3000) answer, and restarts whichever stopped. It also runs two refresh blocks, one after the other:

| When | What | Log |
|---|---|---|
| **Every day from 06:00** | BIS and IMF bulk files → catalogue rows (`universe build`) → all country series (`run-all`, 18 at a time) → scorecard → atlas → API reload | `data/logs/scheduled-daily.log` |
| **Sundays from 07:00** (after the daily block) | company prices (Yahoo, one client) → India from the Scraper → every price jump judged and proven errors corrected → company build, price checks and monthly measures → macro-investing builds (breadth, CFTC, vintages, BIS flows) → US compounders → Taiwan margin → country pairs → new 13F quarters → new European annual reports → atlas | `data/logs/scheduled-weekly.log` |

- Each block writes its day into `data/logs/supervisor.state`. A block that is due starts as soon as the supervisor
  starts.
- A missed day is not repeated: the next run fetches the newest data anyway, so nothing is lost.
- **The newsletter does not depend on this Mac.** Nishkarsh runs on GitHub's machines
  (`.github/workflows/nishkarsh.yml`): Friday 20:17 UTC a preview to the owner, Saturday 02:47 UTC the send. It fetches
  only the ~40 series it prints, straight from their publishers. Details and set-up: `docs/NEWSLETTER.md`.
- **Power matters.** On battery with the lid closed, or when the battery runs out, the Mac sleeps and every job
  pauses. Between 12 and 15 December it slept more than 50 hours this way, and the 45 W charger cannot keep up with heavy work
  (the battery still drains to 0%). Use the Mac's own 61 W charger.

**Start, stop, restart after a shutdown:**

```bash
cd ~/Desktop/Dissertation/dissertation
nohup caffeinate -i scripts/ops/supervise.sh >/dev/null 2>&1 & disown     # start (it also starts the API and viewer)
pkill -f scripts/ops/supervise.sh                                         # stop
echo "daily=$(date +%F)" >> data/logs/supervisor.state                # before starting: skip today's daily refresh
tail -f data/logs/supervisor.log                                      # watch it
```

---

## 6. Now, next, and waiting on you

**Done on 28 and 29 December 2026**
- Caught up: India's prices to 24 December, futures positions (CFTC) and exchange rates to 21 December, shipping
  (PortWatch) to 20 December. The BIS query service has failed since 24 December, so its whole file is read instead.
- European reports: 45 new ones read, and companies matched by home country, by their other names and, when they are
  listed abroad, by name and currency (Airbus in Paris): 2,426 of 3,961 linked to a stock (was 1,830). The
  Sunday job now fetches new ones (from the supervisor's next start).
- Foreign companies with annual reports at the SEC: 702 linked to their share at home (`sec_home_links.parquet`). Company
  values agree within a factor of two in 388 of the 391 cases where both are known. The Candidates page counts both.
- The SEC's bulk facts have no figures from reports under international accounting rules since 6 April 2026 (known issue
  `sec-ifrs-figures-2026`), so company pages take the later years from the quarterly statement files.
- Downloads of gigabytes stop on a phone's hotspot and go on at their next run.

**Done on 16 December 2026 (macro-investing database, 90.5% -> 94.3%)**
- Euro-area 10-year real yield and breakeven from the Bundesbank's inflation-linked Bund yields (2014 on).
- UK (BoE Credit Conditions Survey, 2007) and Japanese (BoJ Senior Loan Officer Survey, 2000) lending surveys.
- UK carry current again (BoE 3-month OIS after the OECD rate stopped); Fed curves refetched (they had ended 4 Dec);
  euro-area international debt securities (sum of the 21 members).
- India's market earnings yield and P/E, bottom-up and point in time, NSE stocks with a share count in the lake
  (about 680 companies in 2017, 2,370 now; market value within 6% of the company table's; 2017 on; Sundays).
- Taiwan's XBRL reports linked to the Taiwan price files.
- The daily refresh now computes carry after the rates it uses (it lagged a day).

**Done on 15 December 2026**
- SEC 6-K download complete: 512,515 of 512,698 reports (183 failed twice; likely missing at the SEC).
- Weekly refresh complete (prices of 43,120 companies). The 1,188 that Yahoo throttled were fetched again at 20:18: all
  stored, none missing. The other 80 misses are symbols that no longer exist.
- Taiwan's 115,671 XBRL reports read into tables (54.4 million numbers).
- China's government yield curve from ChinaBond (249 month ends, March 2006 to November 2026; approved by you on
  15 Dec). Its 10-year equals the OECD's China 10-year in all 154 overlapping months (median gap 0.01 bp).
- European reports parsed again: 1,830 companies matched to a stock (was 1,757).
- Newest-date check: the 31 December 2026 dates on some survey, CAPE and breadth points are the sources' own
  labels, not errors (known issue `period-end-labels`).

**Running or queued**

| Job | State | Log |
|---|---|---|
| Supervisor, API, viewer | always running | `data/logs/supervisor.log` |
| Daily refresh | every day from 06:00 | `data/logs/scheduled-daily.log` |
| Sunday refresh | next on 3 Jan 2027 from 07:00 | `data/logs/scheduled-weekly.log` |
| Hong Kong results announcements (PDF) | asked for on 28 Dec, the 500 largest companies first; waits for Wi-Fi that is not a phone's | `data/logs/bulk-hkex.log` |

**Next (no decision needed)**
- European matching stands at 61% of the filers (target 80%). Most of the rest are unlisted banks, foundations, subsidiaries
  and companies that have left the exchange; the listed ones read by eye stand in `config/filer_links.toml`.
- Second price sources for Singapore and Korea; markets beyond the 48.

**Waiting on you**
- Keys: **EDINET** (Japan reports), **OpenDART** (Korea reports), **KRX** (Korea prices), **Companies House**
  (UK reports before ESEF).
- **China:** BaoStock blocked us on 10 Dec. Tell me if the block is lifted; CNINFO is the alternative (documents,
  not tables).
- **Is this database for non-commercial research?** Then two more sources can be read, whose terms forbid commercial use
  without permission: the Shanghai exchange's company figures (from XBRL reports, 2021 on) and JPX's monthly market P/E
  and P/B files.
- **SEC refresh:** the bulk files are from 2 December. A refresh (about 3 GB) sends the contact saved in
  `config/local.toml`. May it run?
- **China retail sales:** the statistics bureau's data portal answers scripts with 403. Use its monthly press
  releases instead, or a data vendor?
- **India's prices** end with the last lake snapshot (24 December); each new one is made by hand in the Scraper project.
- **Re-classify the 17 markets** added on 8 Dec (6,744 companies), and correct 117 companies whose share at home is filed
  as a copy of a line abroad (Toyota, SK hynix, Brookfield, Vodafone; known issue `class-home-by-legal-form`). Both change
  the panel the model plan was built on, so it is your call.

---

## 7. Commands to copy and paste

All from `~/Desktop/Dissertation/dissertation`. Every job can be stopped and run again: it skips what it already has.

```bash
# look and check
../venv/bin/python scripts/reports/inventory.py              # what is in the database (add --sizes for disk sizes, slow)
../venv/bin/python scripts/reports/track_c_score.py          # macro-investing scorecard
../venv/bin/python -m country_data status            # what is stored, by layer
../venv/bin/python -m country_data verify            # cross-checks between sources
../venv/bin/python -m unittest discover -s tests -t .  # offline tests (127; or: make test)

# country series
../venv/bin/python -m country_data run-all --parallel 18 --no-wikipedia   # everything (what the daily block runs)
../venv/bin/python -m country_data fetch --layer yields_daily             # one layer (or --stage 5, --country USA GBR)
../venv/bin/python -m country_data bulk bis_refresh imf                   # big bulk files
../venv/bin/python -m country_data universe build                         # regenerate config/series_universe.toml

# companies
../venv/bin/python -m country_data equity prices --pause 3   # all company prices (hours; one Yahoo client only)
../venv/bin/python -m country_data equity build              # judges price jumps, then company stats, monthly panels, checks
../venv/bin/python -m country_data jumps                     # only the price jumps: real or error, why, and the corrections
../venv/bin/python -m country_data jumps --announcements     # read the SEC announcements behind the reasons (needs sec_contact)
../venv/bin/python -m country_data equity characteristics    # monthly measures
../venv/bin/python -m country_data eod download|build <market>   # exchange prices: moex pse tsetmc bvl ngx nasdaq

# company reports
../venv/bin/python -m country_data exchange sec --workers 6        # US filers and XBRL facts (~10 min)
../venv/bin/python -m country_data bulk esef && ../venv/bin/python -m country_data esef   # European reports
../venv/bin/python -m country_data bulk twse_xbrl                  # Taiwan report zips (one per quarter)
../venv/bin/python -m country_data exchange twse-xbrl --workers 4  # read them into tables (about 20 min)

# productivity accounts (EU KLEMS, one file a release): download, then store
../venv/bin/python -m country_data bulk euklems && ../venv/bin/python -m country_data fetch --layer productivity

# macro-investing builds (also every Sunday)
../venv/bin/python -m country_data bulk breadth cot vintages bis_flows

# the weekly newsletter, Nishkarsh (the weekly job runs these on GitHub; docs/NEWSLETTER.md)
../venv/bin/python scripts/reports/newsletter.py --preview   # local preview in data/newsletter/<Saturday>/ (make newsletter)
../venv/bin/python scripts/reports/newsletter.py fetch       # only the ~40 series the issue prints
../venv/bin/python scripts/reports/newsletter.py publish --site <clone of the nishkarsh repository>
../venv/bin/python scripts/reports/newsletter.py send --mode draft   # with KIT_API_KEY set: one Kit draft, nothing sent

# the project at a glance: the viewer's Project tab (#/project), and a copy to share by link
../venv/bin/python scripts/reports/project_page.py --out <clone of Jayesh-Luthra>/project   # then push: jayeshluthra.com/project/

# the website by hand (the supervisor normally does this)
../venv/bin/python -m country_data serve            # API on http://127.0.0.1:8000/api
cd frontend && npm run dev                          # viewer on http://localhost:3000
```

After new files are written, `curl -X POST http://127.0.0.1:8000/api/reload` lets the viewer see them. After a code
change, restart the API (stop it; the supervisor starts it again within a minute).

---

## 8. The data in detail

### 8.1 Country series, by stage

Each series has a code `<COUNTRY>.<SOURCE OR GROUP>.<ITEM>`, a row in the catalogue, a file of observations and a
metadata file. Dates are the **end of the period** the value describes (a monthly value is dated the last day of its
month), not the day it was published; add a publication lag before any backtest.

| Stage | What | Main sources |
|---|---|---|
| 1 | Broad stock indices; exchange rates against the dollar and euro (back to 1791 for sterling); country ETFs; volatility indices | Yahoo, ECB, BIS, OECD, IMF, Cboe |
| 2 | Sector indices; market breadth (share of stocks rising); US valuations (CAPE from 1871) | Yahoo, company data, Shiller |
| 3 | Commodities: daily futures; monthly World Bank prices from 1960 | Yahoo, World Bank |
| 4 | Policy rates, 3-month rates, overnight rates; carry against the US | BIS, OECD, central banks |
| 5 | Government bond yields and curves, real yields, credit spreads, lending surveys, financial conditions, CFTC positioning | OECD, Fed, ECB, BoE, BoJ, MoF, BoC, ChinaBond, Chicago Fed, CFTC |
| 6 | Governance, policy uncertainty, leaders | World Bank, EPU and other uncertainty indices, CIA World Leaders |
| 7 | Geography | World Bank |
| 8 | Economy and demographics: growth, prices, trade, balance of payments, public finance, money and credit, long-run history from 1870, productivity (30 countries, 1995-2021), port traffic, defence | World Bank, IMF, BIS, OECD, JST, EU KLEMS, IMF PortWatch, SIPRI (via World Bank) |
| 9 | Companies (section 8.3) | exchanges, Yahoo, the Scraper for India |

Every series also carries a classification from `country_data/core/taxonomy.py`: domain › category › subcategory, plus
instrument, licence class, source, region (UN M49), income group, sector, government level and tenor. A test fails
if any catalogue row is unclassified.

### 8.2 Macro-investing database

Built 11-15 Dec 2026 (`country_data/sources/macro.py`, `country_data/bulk/macro_builds.py`).

| Item | Series | Sources | Layer |
|---|---|---|---|
| Overnight rates | SOFR (2018), EFFR (2000), euro STR (2019), EONIA (1999-2021), SONIA (1997), TONA (1998), CORRA; OECD call-money rates (monthly), the only ones for China and India | NY Fed, ECB, BoE, BoJ, BoC, OECD | `rates_daily`, `rates` |
| Government curves | US Treasury 1M-30Y (H.15, 1962) and zero-coupon 1-30Y (Fed GSW, 1961); euro area AAA 1-30Y (2004); UK 2-30Y (1979); Japan 1-40Y (1974); Canada 2Y to long; **China 3M-50Y month ends (ChinaBond, 2006)** | Fed, ECB, BoE, Japan MoF, BoC, ChinaBond | `yields_daily`, `yields` |
| Real yields, breakevens | US TIPS 5-20Y and 5y5y (1999); UK 5-20Y (1985); Canada Real Return Bond; **Germany 10Y real and breakeven (2014), interpolated between the inflation-linked Bunds** | Fed, BoE, BoC, Bundesbank | `yields_daily` |
| Credit | excess bond premium and GZ spread (1973); Fed SLOOS (1990); ECB bank lending survey; BoC Senior Loan Officer Survey (1999); **BoE Credit Conditions Survey (2007); BoJ Senior Loan Officer Survey (2000)** | Fed, ECB, BoC, BoE, BoJ | `credit`, `credit_quarterly` |
| Financial conditions | NFCI, ANFCI and parts (weekly, 1971); CISS (daily) for the euro area, US, UK, China and 10 euro members | Chicago Fed, ECB | `fin_conditions` |
| Business cycle | OECD leading indicator, business and consumer confidence, retail volumes; European Commission sentiment (1985) | OECD, European Commission | `cycle_monthly` |
| Carry | 3-month rate difference with the US, 16 economies (the UK leg continues with the BoE 3-month OIS rate after the OECD rate stops in Feb 2026; they differ by at most 4 bp a month in 2024-26) | derived | `fx_carry` |
| Positioning | CFTC legacy (1986), financial futures and disaggregated (2006) reports for every market; 23 net-position series | CFTC | `positioning`; `curated/positioning/` |
| Balance of payments | current, goods and services, financial, direct, portfolio and other investment, quarterly, about 156 economies; euro area of 21 from Eurostat | IMF, Eurostat | `macro_quarterly` |
| Bank flows, debt | cross-border bank claims and liabilities, international debt securities, 50 markets and the euro area (its debt securities are the sum of the 21 members, 1997 on) | BIS | `bis_flows` |
| Equity breadth, valuation | share of stocks rising, with positive 12-1 momentum and near a 52-week high (48 markets and the euro area); US CAPE, P/E, dividend and earnings yield (1871); **India earnings yield and P/E, point in time, NSE stocks with a lake share count (2017; `country_data/equity/valuation.py`)** | company data, Shiller | `equity_breadth`, `equity_valuation` |
| Data vintages | Philadelphia Fed real-time data (US GDP, deflator, consumption, unemployment, production, every vintage since 1965); OECD revision editions for 21 economies | Philadelphia Fed, OECD | `curated/vintages/` |

- **Checks (12 Dec):** H.15 against the OECD US 10-year: median gap 0.2 bp. Fed zero-coupon 10-year against H.15 par:
  11.6 bp (zero and par yields differ by construction); the same curve's par yield: 9.2 bp. BoE against OECD UK:
  6.5 bp; MoF against OECD Japan: 2.5 bp; EFFR against SOFR: 2 bp. CFTC longs equal open interest in 100% (legacy,
  disaggregated) and 99.7% (financial futures) of market-weeks. The ECB AAA curve sits 58 bp under the OECD
  euro-area 10-year, which averages all members: a different measure. ChinaBond's 10-year equals the OECD China 10-year
  in all 154 overlapping months (2014-2026; median gap 0.01 bp, largest 0.53 bp).
- **Not available:** India's FBIL and RBI rates (captcha), China's Shibor (site unreachable); financial-conditions
  indices for Japan, Canada and India (charts only); renminbi and rupee futures (not in CFTC reports); an OECD
  euro-area leading indicator. The Fed's data portal, which serves H.15 and the SLOOS, retires its packages in
  March 2027.

### 8.3 Companies

- **Universe:** the plan covers 52 stock markets: the 50 largest by value (World Bank), plus Taiwan and Finland.
  48 of them have price files, 54,079 companies in all. The other four have no usable source: Kazakhstan, Morocco,
  Pakistan (the exchange blocks scripts) and Luxembourg.
- **Where prices come from:** exchange files where they exist (Brazil B3 from 1986, Taiwan TWSE from 2004, China
  BaoStock, India NSE from 1994, Russia MOEX from 1997, Philippines, Iran, Peru, Nigeria), Yahoo for the rest
  (personal use only). India comes from the Scraper's database (NSE from 2010) joined to NSE's own files for
  1994-2010.
- **Delisted companies** are included for India, China, Taiwan, Brazil, Nigeria, Russia, Iran and Peru (4,395 on
  10 Dec). Elsewhere today's listed companies only, so long-run averages there are biased toward survivors.
- **Each company gets:** security type (common, preferred, depositary receipt, fund, REIT, ...), listing type
  (primary or secondary, with the rule that decided it), sector and industry, and size (mega to nano, by US-dollar
  market value). These are rules of thumb (`country_data/equity/classify.py`).
- **Checks:** daily returns match a second source on 99.5% of days (US, Nasdaq), 99.99% (Taiwan, TWSE), 99.4%
  (Brazil, B3) and 99.7% (India, the Scraper against Yahoo).
- **Large price jumps are judged one by one** (`country_data/quality/jumps.py`, 23 Dec 2026): a real move, a data
  error, a single price tick in a penny share, or unclear, each with its evidence: Nasdaq's own prices, the company's
  other listing, a split on record, the exchange's daily limit, and how the share traded that day. Tested on companies
  held back from tuning, a jump called real was real in 99% of cases. Only errors with a second proof are corrected,
  and only when prices are read (`corrections.parquet`): the downloaded files stay as the source sent them. Real jumps
  get their likely reason from the company's SEC filings of that day, a market-wide or industry-wide move, or a share
  consolidation (`jump_reasons.py`). The viewer's Candidates page lists them per market.
- **Monthly measures** (`equity characteristics`, using only prices known at each month end): momentum, reversal,
  volatility, maximum return, skewness, 52-week high, zero-return days, illiquidity (Amihud), bid-ask estimates,
  beta and idiosyncratic volatility. The US momentum factor correlates 0.83 with Ken French's (636 months).
- **Rupee conversion** splices BIS official exchange rates (USD/INR daily from 1973, monthly from 1957) with Yahoo
  for the days after BIS's latest date.

### 8.4 Company reports (filings)

| Source | Markets | What | Command | State on 15 Dec |
|---|---|---|---|---|
| SEC companyfacts and FSDS | US and foreign SEC filers | XBRL numbers from 10-K, 10-Q, 20-F and 40-F (17.8 million) | `exchange sec --workers 6`, `fsds`; `exchange sec-foreign` links foreign filers to their share at home | stored to 2 Dec; 702 foreign companies linked |
| SEC 8-K | USA | earnings-release dates and texts (448,388) | `exchange sec-8k`, `exchange earnings-docs` | stored |
| SEC 6-K | foreign companies filing in the US (Canada, UK, China, Brazil, Israel, Japan, ...) | interim reports and press releases, text (512,515) | `exchange foreign-docs` | **complete** (183 failed twice) |
| SEC 13F | US-listed securities | fund holdings, as known at the time | `bulk sec_13f`, `exchange sec-13f` | stored; new quarters weekly |
| ESEF | EU, EEA and UK (30 countries; not Ukraine) | annual IFRS reports; headline numbers matched to stocks by LEI and name | `bulk esef`, then `esef` | stored and parsed to 17 Dec: 3,961 companies, 2,426 matched |
| MOPS (TWSE) | Taiwan | every company's quarterly XBRL report, 2013Q1-2026Q3 | `bulk twse_xbrl`, then `exchange twse-xbrl` | **read into tables on 15 Dec** (54.4 million numbers); linked to price files on 16 Dec (2,366 of 3,204 company codes) |
| The Scraper | India | figures from FY2015 with availability dates; call transcripts, presentations, annual reports | `india` | stored |
| BaoStock | China | quarterly financial tables from 2007 | `exchange baostock-fin` | **stopped**: BaoStock blacklisted us on 10 Dec |
| HKEXnews | Hong Kong | results announcements (PDF) | `bulk hkex` | started on 28 Dec: the largest companies first, on Wi-Fi only |

How the Taiwan tables are built (`country_data/filings/twse_xbrl.py`): one file per quarter in
`data/curated/equity/exchange/TWN/xbrl/`, one row per reported number of the whole company (breakdowns left out),
with the period's start and end dates. Q2 and Q3 reports hold both three-month and year-to-date figures, and Q4
holds the full year, so always use the start and end columns. Report types: `cr` consolidated, `ir` individual (a
company without subsidiaries), `er` parent company only. `_summary.json` has the balance check per quarter.
`exchange/TWN/xbrl_links.parquet` maps each company code to its price file (`.TW`, `.TWO` or delisted `TWN:`), with
how many report quarters have prices at the quarter end: 2,366 of 3,204 codes are linked (the rest are emerging-board
and unlisted public companies, which also file with MOPS), and 97,871 of 100,576 linked company-quarters are priced.

- **Need a key from you:** Japan (EDINET), Korea (OpenDART; KRX refuses scripts with 403), the UK before ESEF
  (Companies House).
- **Skipped because the site blocks scripts or its terms forbid them:** Malaysia, Indonesia, South Africa
  (Cloudflare), Thailand (Incapsula), Australia (terms page), Brazil (CVM returns 403), Canada (SEDAR+ terms),
  Pakistan (PSX), and since 28 Dec Saudi Arabia, Kuwait, Turkey, Peru and Dubai (they refuse scripts), Germany's company
  register and Israel's MAYA (their rules forbid bulk collection). Companies from these markets that file with the SEC
  are covered by the SEC rows.
- **Not on filings.xbrl.org:** Germany, Ireland, Switzerland.

### 8.5 Other datasets

- **Country pairs** (`data/curated/dyads/`, licences in `SOURCES.csv`): alliances, disputes, armed conflict, UN
  voting, diplomacy, defence cooperation, trade (CEPII gravity, IMF monthly trade) and military capabilities.
- **US disclosures:** insider transactions (2006), short volume (FINRA, 2018), 13F holdings.
- **Taiwan margin trading** (2001): margin and short-sale balances per stock and market.
- **Atlas** (`data/curated/atlas/atlas.md`): a text summary per country, rebuilt daily.
- **Excluded:** Wikipedia and Wikidata text, kept in `data/excluded/` for reference only (primary sources rule).

---

## 9. The viewer (the local website)

Open <http://localhost:3000>. It is built for people who are new to economic data as well as experts: five
places named by what you want to do, plain words for units and terms, and a source line on every series. The address
bar keeps your place (for example `#/countries/IND` or `#/series/IND.IMF.CPI_YOY`), so Back and shared links work.

| Place | What it does |
|---|---|
| **Home** | One search box for countries, indicators and companies (results grouped, in plain names), starting questions that open the right page, inflation and central bank rates for key countries, and the best and worst stock markets over a year |
| **Countries** | Pick a country, then one page: a summary in sentences, key numbers (latest, a year earlier, the change in words, period), every stored series grouped by topic with a sticky bar to jump between topics, politics, leaders and geography. Each row opens its series page |
| **Series page** | One series: unit and frequency in words, the latest value and its change from a year earlier, a chart or table, highest and lowest, source, terms of use and an OK or Check mark from the automatic checks |
| **Find companies** | Ready-made lists in plain words (for example "Large, steady dividend payers"), then market, sector and size, with everything else under More filters; applied filters show as removable chips; click a company for its prices |
| **Compare** | Up to 8 series and companies on one chart (growth from 100 or actual values; own currency or rupees); growth, swings, worst fall and correlations sit behind Analyse |
| **World map** | Market × sector returns over 1-10 years, blue for rises and orange for falls, with a "how to read this" note; a cell opens its history and its companies. Built from today's listed companies, so it favours survivors |
| **India** | Weekly picks, a research page per listed company, market, screens, portfolio and risk, own index, alerts, tax and the track record. Read from the India research engine, a separate program: start it with `ideation serve` in the `Scraper-RA-X-Agent` project (port 8100, this machine only; `NEXT_PUBLIC_RESEARCH_URL` changes the address). The rest of the viewer works without it |
| **Data and sources** (footer) | What is stored per market, known gaps and problems (`config/known_issues.toml`) and download progress, in one place |
| **Ask a question** (header button, and Ask on rows and pages) | A chat that answers by looking things up in the local store and lists each lookup. It knows which page you are on and offers questions to fit, and has fixed definitions for common terms that work without a key. Needs an Anthropic key in `config/local.toml`; the question and the looked-up results are sent to Anthropic's API. It describes data and does not give investment advice. When the India research engine runs, questions about Indian companies, screens and the weekly picks go to it instead; it works without a key, and with its own OpenAI key it sends the question and the looked-up results to OpenAI |

The Country scorecard (built before the collect-first rule, not maintained) and Models (paused) are hidden; add
`?research=1` to the address to show them.

The layout follows the design study in `../reports/Simple investing data viewer design.md` (outside the repository).
Still to do from it: a full company page (key figures with definitions, peers, quarterly and yearly results), an
explanation mode for charts in the Ask panel, and tests with first-time users.

Filters on the Compare series list: country, stage, layer, domain › category › subcategory, sector, region, income group, frequency,
source, instrument, licence, history start and quality flags.

---

## 10. Rules we follow

- **Primary sources only.** Official statistics offices, central banks, exchanges and regulators. No Wikipedia. A
  data vendor needs your approval first (BaoStock, approved 10 Dec; ChinaBond, approved 15 Dec).
- **Never get around a block.** A captcha, a bot check, a 403 or a terms page means stop; the source is recorded
  as skipped in `config/known_issues.toml`.
- **Be polite to websites:** one client per website, one Yahoo client, the SEC at most 9.5 requests a second in
  total.
- **Write files whole:** downloads go to a temporary file and are renamed when complete, so a crash never leaves a
  half file.
- **No new software packages without your approval.**
- **Longest history:** fetch from each source's first date; join sources only when they agree where they overlap.
- **Privacy:** the repository is public. No personal details, and no data files, go into it.

---

## 11. Licences, caveats and known problems

The full list of data problems is `config/known_issues.toml` (viewer: Data and sources › Known gaps and problems). The most important ones:

- **Yahoo** (indices, ETFs, futures, FX, most company prices): personal research use only; never publish raw
  series. Index levels are price indices except the DAX and Ibovespa. WTI's −37.63 on 2020-04-20 is real.
- **Open data:** BIS, ECB, World Bank (CC BY 4.0), OECD (CC BY 4.0), IMF (free reuse with attribution; commercial
  reuse needs permission), central banks (attribution), CFTC and Fed (public domain), Eurostat and the European
  Commission (reuse with attribution), Shiller (free with citation), JST (CC BY-NC-SA). ChinaBond has no terms of
  use on its site; it is used with your approval.
- **Dates are period ends, not publication days.** OECD monthly data lags by weeks; WGI for year Y appears around
  September of Y+1; survey rounds (Fed SLOOS, ECB lending survey) are dated by the quarter they are run in.
- **Survivorship:** outside the eight markets with delisted companies, company data is today's listed companies.
- **Price files are flagged, not edited**, when they show a >50% move that reverses within 5 days, mostly zero
  volume, or stale prices. Flagged companies are kept out of market aggregates. Read prices with
  `country_data.equity.prices.read_prices` (it drops Yahoo's bad Tel Aviv Friday rows).
- **Euro area:** Bulgaria joined on 1 Jan 2026, so euro-area series now use the 21-member aggregate.
- **Gaps:** no free policy rate or yields for Taiwan or Singapore; no EPU for the Netherlands, Switzerland, the euro
  area, Taiwan or Hong Kong; no free source for the items in section 2.2.

---

## 12. Glossary: plain words for technical terms

| Word | Meaning |
|---|---|
| **Series** | A list of numbers over time for one thing, like "India's inflation, every month since 1957" |
| **Layer** | A group of similar series fetched together, like `yields_daily` (daily bond yields) |
| **Stage** | A bigger group of layers (stages 1-9, section 8.1) |
| **Catalogue** | The list of every series we want: `config/series.toml` and `config/series_universe.toml` |
| **Observation / data point** | One number on one date in a series |
| **Parquet** | The file type of the clean tables: compact, fast, and readable by Python, R and Excel add-ons |
| **Raw / curated** | Raw = as downloaded; curated = cleaned and checked |
| **Manifest** | A record of one run: what was stored, what changed, what failed |
| **Supervisor** | The script that keeps everything running and refreshes the data on schedule |
| **API** | The small local server (port 8000) that hands data to the viewer |
| **Viewer** | The local website (port 3000) |
| **Filing / report** | A document a company must publish: annual report, quarterly report, press release |
| **XBRL / inline XBRL** | Reports with every number tagged by meaning ("Revenue", "Assets"), so a computer can read them |
| **ESEF** | The European rule that listed companies publish annual reports in inline XBRL |
| **SEC, 10-K, 10-Q, 8-K, 6-K, 20-F, 13F** | The US regulator and its report types: annual, quarterly, news, foreign news, foreign annual, fund holdings |
| **Delisted** | A company no longer traded (bought, merged or failed). Keeping them avoids "survivorship bias" |
| **Yield curve** | Interest rates on government bonds of different lengths (3 months to 50 years) on one date |
| **Carry** | How much more one country's short-term interest rate pays than another's |
| **Positioning (CFTC)** | How many futures contracts different kinds of traders hold, long or short, each week |
| **Vintage** | A number as it was first published, before later revisions |
| **Breadth** | The share of a market's stocks that are rising |
| **CAPE** | Price divided by ten-year average earnings, a measure of how expensive a stock market is |
| **bp (basis point)** | One hundredth of a percentage point (0.01%) |
| **Track A / B / C** | The plan's three parts: A country macro, B companies (prices and reports), C macro-investing |
