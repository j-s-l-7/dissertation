# dissertation

This folder holds country-level market, rates, political, geographic and macro data for the countries a
resident Indian can reach through GIFT City (GIFT IFSC). It has three parts:

- `country_data/`: the scrapers and parquet store.
- `country_data/api.py`: a local FastAPI service.
- `frontend/`: a Next.js viewer for browsing and studying the data by hand. It is built the same way as
  the Rebirth Assistant frontend (Next 16, React 19, Tailwind v4, an `/api` backend).

Everything stays on this machine. Nothing is published, and Yahoo data is personal-use only.

What is collected, what is still missing and in what order is tracked in `docs/DATASET_PLAN.md`. The viewer's
**Completion** tab gives live counts per country (series, companies and filings: stored, running, unavailable),
and **Data quality** lists every known issue (`config/known_issues.toml`), including each source skipped
because it blocks scripts.

## Run

```bash
cd dissertation
nohup caffeinate -i scripts/supervise.sh >/dev/null 2>&1 & disown   # usual way: keeps API and viewer up, runs the refreshes
../venv/bin/python -m country_data run-all --parallel 18 --no-wikipedia   # all country scrapers at once (about 1-2 min)
../venv/bin/python -m country_data serve                   # API on http://127.0.0.1:8000/api
cd frontend && npm run dev                                 # viewer on http://localhost:3000
```

Wikipedia and Wikidata jobs are left out of every refresh (primary sources only), and the text collected
earlier was moved to `data/excluded/`.

Other commands:

```bash
../venv/bin/python -m country_data rank                    # country priority list
../venv/bin/python -m country_data fetch --stage 1         # one stage; or --layer fx_official; --country USA GBR
../venv/bin/python -m country_data text wikipedia          # politics/geography text: excluded from the dataset, kept for reference
../venv/bin/python -m country_data status                  # what is stored
../venv/bin/python -m country_data equity universe         # company list per market (Yahoo screener)
../venv/bin/python -m country_data equity prices           # full daily price history per company (hours; resumable)
../venv/bin/python -m country_data equity sectors          # sector and industry per company
../venv/bin/python -m country_data equity classify         # security type, listing type, size (offline, seconds)
../venv/bin/python -m country_data equity delisted         # delisted companies from exchange files (China, Taiwan, Brazil)
../venv/bin/python -m country_data equity build            # company stats, monthly panels, market x sector, coverage
../venv/bin/python -m country_data exchange sec --workers 6   # US filers, delistings, XBRL facts, annual table (~10 min)
../venv/bin/python -m country_data universe probe|build|economies      # top-50 markets: Yahoo candidates, catalogue rows, economy list
../venv/bin/python -m country_data india-history download|build|splice # India: NSE daily files 1994-2010
../venv/bin/python -m country_data eod download|build <market>         # exchange end-of-day prices: moex pse tsetmc bvl ngx (nasdaq: US check)
../venv/bin/python -m unittest discover -s tests -t .      # offline tests
```

Re-running is safe. New values overwrite stored ones on the same date, and each manifest counts how
many past values the source revised. Each series has its own metadata file, so parallel scrapers never
overwrite each other. After a run, `POST /api/reload` (or restarting `serve`) picks up new series.

## Supervisor and scheduled refresh

`scripts/supervise.sh` keeps the store working while the laptop is on. Every minute it checks the API
(`/api/health`; an HTTP error counts as down) and the viewer, and restarts whichever stopped answering. It also
runs two refresh blocks, one after the other in the same loop, so there is never more than one Yahoo client:

- **Daily from 06:00:** BIS and IMF bulk files, catalogue rows (`universe build`, which rewrites
  `config/series_universe.toml`), the country series (`run-all --parallel 18 --no-wikipedia`), scorecard,
  atlas, API reload. Log: `data/logs/scheduled-daily.log`.
- **Sundays from 07:00:** company prices (Yahoo, one client), India from the latest Scraper lake snapshot plus
  the NSE 1994-2010 splice, company stats and characteristics, US compounders, TWSE margin days, country pairs,
  new 13F quarters, atlas. Log: `data/logs/scheduled-weekly.log`.

```bash
nohup caffeinate -i scripts/supervise.sh >/dev/null 2>&1 & disown   # start (survives closing the terminal)
pkill -f scripts/supervise.sh                                       # stop
```

Each block records its day in `data/logs/supervisor.state` (`daily=YYYY-MM-DD`, `weekly=YYYY-MM-DD`). A block
that is due runs as soon as the supervisor starts, so when restarting after 06:00 on a day whose refresh should
not run again, append that day's `daily=` line first. The supervisor's own log is `data/logs/supervisor.log`.

**Power.** Keep the laptop on mains power, ideally with the Mac's own adapter: a 25 W USB-C charger cannot keep
up under heavy load. On battery with the lid closed the Mac goes into clamshell sleep, which `caffeinate -i`
cannot prevent, and a flat battery stops every job. The long downloads (6-K, ESEF, Taiwan, Hong Kong, BaoStock)
are not supervised. The commands to relaunch them after a shutdown are in `docs/DATASET_PLAN.md` (section 5,
Restarts); they all resume where they stopped.

launchd is not used: macOS protects `~/Desktop`, and launchd jobs would need Full Disk Access for `/bin/zsh`
and Python. The plists in `scripts/launchd/` are kept for that case; the copies installed in
`~/Library/LaunchAgents` still point to the folder's old location and do nothing.

## Operating rules

The full list is in `docs/DATASET_PLAN.md` (section 5). In short:

- **Sources:** primary sources only (no Wikipedia). A vendor-compiled source needs the user's approval
  (BaoStock financials, approved 2026-12-10).
- **Blocks:** never work around a bot check, a 403 or a terms page. Record the source as skipped in
  `config/known_issues.toml` instead.
- **Rates:** SEC at most 9.5 requests a second in total and one SEC job at a time; one Yahoo client; one
  client per host.
- **Writes:** the bulk downloaders write to a temporary file and rename it when complete, so an interrupted job
  leaves no truncated file.
- **Packages:** no pip installs without the user's approval.

## Stages (fetch order)

| Stage | What | Sources |
|---|---|---|
| 1 | Broad indices; FX vs USD; official FX vs EUR; BIS official FX vs USD (daily from 1953-94, monthly from 1957; GBP from 1791); US-listed country ETFs (what NSE IX sells) | Yahoo, ECB, BIS |
| 2 | Sectors (ETFs where no free index history exists) | Yahoo |
| 3 | Commodities: daily futures; monthly Pink Sheet from 1960 | Yahoo, World Bank |
| 4 | Policy and 3-month rates; Brazil Selic daily | BIS, OECD, BCB |
| 5 | 10Y yields (monthly; daily for EA, Japan from 1974, Canada); spread vs US 10Y | OECD, ECB, Japan MoF, Bank of Canada |
| 6 | Governance (WGI); policy uncertainty (EPU); leader timelines; politics text as of each date | World Bank, EPU, Wikidata, Wikipedia |
| 7 | Geography indicators; capital and distance to New Delhi; geography text | World Bank, Wikidata, Wikipedia |
| 8 | Economy and demographics: population, age structure, GDP per capita, inflation, CA; government debt and balances (central from 1950, long-run public debt from 1800) | World Bank, IMF |
| 9 | Company data: about 53,000 securities in 48 markets on 10 Dec 2026, 4,395 of them delisted (live counts in the Completion tab); full daily prices, dividends, splits; sector, industry, security type, listing type, size | Yahoo; exchange files (B3, TWSE, BaoStock, NSE, MOEX, PSE, TSETMC, BVL, NGX); the Scraper lake for India; rules in `classify.py` |

## Ranking

`config/countries.toml` scores each country as relevance × (6 − time_to_data).

- **relevance:** how much the market matters to Indians investing abroad via GIFT City.
- **time_to_data:** how easy it is to get all stages for free.
- **access tags:** `now`, `now_press` (press reports only), `announced`, `indirect` (through funds).

The evidence is in `../reports/GIFT City country data priority.md`. IFSCA regulates GIFT IFSC and RBI's
LRS governs the remittance. SEBI circulars cover only the IFSC-FPI route and the onshore MF overseas cap.

## Layout

```
data/curated/obs/<layer>/<code>.parquet   (code, date, value): same shape as the Scraper lake's macro.series_daily
data/curated/meta/<code>.json             per-series metadata, licence and quality (series.parquet = snapshot)
data/curated/text/*.parquet               politics_<ISO> (dated Wikipedia snapshots), geography_<ISO>, geo_facts
data/curated/events/leaders*.parquet      dated heads of government/state, plus a vintage per fetch
data/manifests/<run>.json                 per-run record: rows, dates, gaps, revisions, failures
data/logs/<run>/<scraper>.log             one log per scraper from run-all
data/curated/equity/company.parquet       company universe (one row per Yahoo symbol); universe/<date>.parquet keeps every build
data/curated/equity/prices/<ISO3>/<symbol>.parquet    symbol, date, OHLC, adj_close, volume, available_from
data/curated/equity/actions/<ISO3>/<symbol>.parquet   dividends and splits
data/curated/equity/sectors.parquet       sector and industry (Yahoo screener)
data/curated/equity/classification.parquet  security type, listing type (+ rule), sector, industry, size
data/curated/equity/exchange/<ISO3>/      exchange-sourced listings, prices and filing figures (CHN/financials/<table>/<year>Q<q>.parquet, EUR/esef_annual.parquet)
data/raw/<source>/                        raw downloads (sec_foreign, esef, twse_xbrl, hkex, bis, imf, ...)
```

Dates are reference-period ends. A monthly value is dated on the last day of its month, and an annual
value on 31 Dec. They are not publication dates: OECD monthly data lags by weeks, and WGI for year Y
appears around September of Y+1. Add an `available_from` lag before any backtest.

## Classification

Every series carries a taxonomy from `country_data/taxonomy.py`. The levels are domain › category ›
subcategory (for example Macroeconomy › Public finance › Government debt), plus these facets:
- instrument, licence class and source
- region and sub-region (UN M49, `config/regions.toml`)
- sector (the same 11 sectors as companies; each sector series keeps its own scheme: GICS, ICB, TOPIX-17 or
  Hang Seng)
- government level (central, general, long-run public) and tenor

A test fails if any catalogue row is unmapped. There is no developed/emerging label, because MSCI's
classification page could not be fetched and that label should come from a dated source.

Companies get:
- **security type:** common, preferred, unit, B share, depositary receipt, fund or trust, REIT, shell/SPAC
- **listing type:** primary, or secondary with the primary symbol and the rule that decided it
- **sector and industry:** Yahoo's 11 sectors and about 145 industries
- **size:** USD market cap, converted at the stored FX close: mega ≥ 200bn, large ≥ 10bn, mid ≥ 2bn,
  small ≥ 300m, micro ≥ 50m, nano below

How listing type is decided:
- Listings are grouped by normalised name across markets.
- The home market comes from the legal form (AG, plc, Inc., S.A.B. de C.V., ...), then the reporting
  currency. Xetra loses ties.
- Three foreign boards are marked secondary by rule: LSE `0XXX.L` lines, Brazilian BDRs and the Mexican SIC.

These are heuristics. ISIN country prefixes from official exchange lists would settle domicile properly.

The 17 markets added to the universe on 8 Dec 2026 (6,744 companies) have no classification yet, so they are
missing from the characteristics and the model panel until `equity classify` is re-run. That waits for the
user's decision, because it changes the panel the model pre-registration was built on.

## Viewer

- **Explore:**
  - Up to 8 series, one y-axis. Each series keeps its colour while selected.
  - Series can be rebased to 100 or shown as levels, and prices can be shown in INR or local currency.
  - Shows CAGR, volatility, drawdown, monthly-return correlations, a table view and CSV export.
- **Country profile:**
  - Access routes; capital and distance to New Delhi.
  - Latest values with a one-year change (click a row to plot it).
  - Leader timeline, Wikipedia politics text as of each date, and geography text.
The tabs follow what you do with the data:

- **Compare:** up to 8 series and companies on one chart (rebased or levels, local currency or INR), with
  CAGR, volatility, drawdown, correlations, a table view and CSV export. "Add a company" searches the
  company universe.
- **Screen companies:**
  - Category filters: market, exchange, sector › industry, security type, listing type, size and price data
    quality.
  - Metric filters (min–max): 1-year and 5-year return, volatility, worst drawdown, traded value, dividend
    yield, market cap and the year price history starts.
  - Flagged price histories are hidden by default.
  - Click a company for its chart and "Add to Compare".
- **Markets:**
  - A market × sector heatmap of median or equal-weight returns over 1, 3, 5 or 10 years, in INR or local
    currency.
  - It is built bottom-up from today's primary common stocks, so it is survivor-biased. Use the official
    indices as the benchmark.
  - Click a cell for its index.
- **Country profile, Coverage** (companies and price history per market, delisted companies, verification)
  **and Data quality.**
- **Ask the data** (button in the header, on every tab): a chat panel where Claude answers questions by calling
  read-only tools over the local store: series search and values, the company screener, company detail and
  prices, SEC annual figures, market x sector returns and indices, coverage and verification. Each answer
  shows the lookups it made as chips (hover for the exact call).
  - The loop runs in the local API (`country_data/chat.py`, Messages API, Claude Opus 5.5, adaptive thinking,
    medium effort, server-side refusal fallback). Conversations stay in the API's memory; the question and
    the tool results Claude reads are sent to Anthropic's API. No tool can read files, run code or go online.
  - Needs the `anthropic` package (`../venv/bin/python -m pip install anthropic`) and a key: add `anthropic_api_key = "sk-ant-..."` to `config/local.toml` (git-ignored) or set
    `ANTHROPIC_API_KEY` (the file is read on each question, no restart). Without one the panel says so.

The browser never loads raw panels. `equity build` precomputes per-company stats, monthly panels and the
market × sector table, and recomputes only symbols whose price file changed.

- **Filters (all stages and layers):**
  - stage and layer; domain › category › subcategory; sector; government level
  - region and sub-region, frequency, source, instrument, licence
  - history start ("starts by 1950"), quality flags
  - Each option shows its count under the other active filters. Stage 9 opens the Companies tab.
- **Data quality:** every series with its source, licence and checks (non-positive values, staleness, gaps).

INR conversion goes back well before Yahoo's Dec 2003 start. It splices three FX sources:
- **BIS official rates:** used wherever they exist. USD/INR is daily from 1973 and monthly averages from
  1957; other currencies start daily between 1953 and 1994.
- **Yahoo:** only for the days after BIS's last published date (BIS lags about a week).
- **BIS monthly averages:** only before BIS daily begins.

Before 1999, single-country euro-area series (DAX, CAC, FTSE MIB, AEX, ISEQ and those markets' company prices)
convert with BIS's country series, which move with the Deutsche mark, French franc, lira, guilder or Irish
pound at the fixed euro rate. Multi-country euro series (EURO STOXX, STOXX sectors) use BIS's synthetic euro.
In Aug-Dec 1992 that difference is large: the lira fell 32% against the dollar, the mark 9%, the synthetic
euro 14%.

Only FX known on or before each date is used, within 40 days, so monthly segments still apply. Dates before
a currency's FX history drop out. Rates, yields and indicators are never converted.

## Filings

Company reports, by source. "In progress" means downloading on 10 Dec 2026; the Completion tab shows where each
job stands.

| Source | Markets | What | Command | Status |
|---|---|---|---|---|
| SEC companyfacts and FSDS | US and foreign SEC filers | XBRL financial facts (17.8M) from 10-K, 10-Q, 20-F and 40-F filings | `exchange sec --workers 6`, `fsds` | stored |
| SEC 8-K | USA | earnings-release dates and texts | `exchange sec-8k`, `exchange earnings-docs` | stored |
| SEC 6-K | foreign private issuers (CAN, GBR, CHN, BRA, ISR, JPN and others) | interim reports and press releases, text | `exchange foreign-docs --worker N --workers 6 --rate 9.5` (`scripts/sec_rebalance.sh`) | in progress |
| SEC 13F | US-listed securities | institutional holdings, point in time | `bulk sec_13f`, `exchange sec-13f` | stored; new quarters weekly |
| ESEF (filings.xbrl.org) | EU, EEA and UK: 27 countries, not Ukraine | annual IFRS reports (xBRL-JSON); headline figures linked to symbols by LEI and name | `bulk esef`, then `esef` | stored and parsed, 11 Dec: 17,628 filings from 30 countries, 3,961 companies, 1,757 linked to a symbol |
| Scraper lake | IND | fundamentals from FY2015 with availability dates; call transcripts, presentations and annual reports (indexed by `india_docs.py`) | `india` | stored |
| MOPS (TWSE) | TWN | one zip a quarter of every company's inline-XBRL report, 2013Q1-2026Q3 | `bulk twse_xbrl` | stored (55 of 55 quarters, 4 GB, 11 Dec); no reader yet |
| BaoStock (vendor-compiled, approved 2026-12-10) | CHN | quarterly profit, balance sheet, cash flow, operation, growth and DuPont tables from 2007, with publication dates | `exchange baostock-fin` | stopped: BaoStock blacklisted the connection on 10 Dec; profit table for 2026Q1-Q3 only (known issue `src-baostock-blacklist`) |
| HKEXnews | HKG | results announcements (final, then interim) as PDFs, newest first; stops at 25 GB free disk | `bulk hkex` | in progress; figures not extracted |

- **Need a key from the user:** Japan (EDINET), Korea (OpenDART; KRX also answers scripts with a 403), the UK
  before ESEF (Companies House).
- **Skipped because the site blocks scripts or its terms forbid them:** Malaysia, Indonesia and South Africa
  (Cloudflare), Thailand (Incapsula), Australia (documents behind a terms page), Brazil (CVM returns 403), Canada
  (SEDAR+ terms) and Pakistan (PSX). See `config/known_issues.toml` and the plan's SKIP rows.
- **No filings on filings.xbrl.org:** Germany, Ireland and Switzerland.
- Firms from any of these markets that file with the SEC are covered through the SEC rows.

## Macro-investing database (Track C)

Built 11-12 Dec 2026 (`country_data/sources/macro.py`, `country_data/macrodb.py`). `scripts/track_c_score.py`
scores the plan's essential Track C items (docs/DATASET_PLAN.md section 3) for the seven economies of its checklist
(US, euro area, UK, Japan, Canada, China, India). On one rubric, counting only series that are current: 44% for the
catalogue as committed before this work (`--baseline`), 90.5% on 12 Dec (118.5 of 131 cells), or 88.4% if the
three exclusions not yet checked at source count as missing. Cells with no free primary source are left out of the
share and named in `config/known_issues.toml`.

| Item | Series | Sources | Layer |
|---|---|---|---|
| Overnight rates | SOFR (2018), EFFR (2000), euro STR (2019), EONIA (1999-2021), SONIA (1997), TONA (1998), CORRA; OECD call-money rates (monthly), the only ones for China and India | NY Fed, ECB, BoE, BoJ, BoC, OECD | `rates_daily`, `rates` |
| Government curves | US Treasury 1M-30Y (H.15, 1962) and zero-coupon 1-30Y (Fed GSW, 1961); euro area AAA 1-30Y (2004); UK nominal spot 2-30Y (1979); JGB 1-40Y (1974); Canada 2Y to long | Fed, ECB, BoE, Japan MoF, BoC | `yields_daily` |
| Real yields, breakevens | US TIPS real and breakeven 5-20Y and 5y5y (1999); UK real and implied inflation 5-20Y (1985); Canada Real Return Bond and breakeven | Fed, BoE, BoC | `yields_daily` |
| Credit | excess bond premium and GZ spread (1973); Fed SLOOS (1990); ECB bank lending survey; BoC Senior Loan Officer Survey (1999) | Fed, ECB, BoC | `credit`, `credit_quarterly` |
| Financial conditions | NFCI, ANFCI and subindices (weekly, 1971); CISS (daily) for the euro area, US, UK, China and 10 euro members | Chicago Fed, ECB | `fin_conditions` |
| Business cycle | OECD leading indicator, business and consumer confidence, retail volumes; European Commission sentiment for the euro area and its four largest members plus the Netherlands (1985) | OECD, European Commission | `cycle_monthly` |
| Carry | 3-month rate differential over the US, 16 economies | derived | `fx_carry` |
| Positioning | CFTC legacy (1986), financial futures and disaggregated (2006) reports for every market as tables; 23 net-position series (S&P 500, Treasuries, major currencies, gold, oil, copper) | CFTC | `positioning`; `curated/positioning/` |
| Balance of payments | current, goods and services, financial, direct, portfolio and other investment accounts, quarterly, about 156 economies; euro area (21 members, from 1999) from Eurostat | IMF, Eurostat | `macro_quarterly` |
| Bank flows, debt | cross-border bank claims and liabilities (stocks and adjusted flows), international debt securities, 50 markets and the euro area | BIS (stored bulk files) | `bis_flows` |
| Equity breadth, valuation | share of stocks advancing, with positive 12-1 momentum, and near their 52-week high (48 markets and the euro area, from the company data); US CAPE, P/E, dividend and earnings yield (1871) | derived, Shiller | `equity_breadth`, `equity_valuation` |
| Data vintages | Philadelphia Fed real-time data (US GDP, deflator, consumption, unemployment, industrial production, every vintage since 1965); OECD revision editions for 21 economies (CPI, production, retail, employment, GDP, CLI and others) | Philadelphia Fed, OECD | `curated/vintages/` |

- **Builds:** `python -m country_data bulk bis_flows cot vintages breadth`, in the supervisor's Sunday block; the
  catalogue rows refresh with the daily run-all. The BIS extract reruns only when the BIS files change.
- **Checks (12 Dec):** H.15 vs OECD US 10-year, median 0.2 bp. The plan's 10 bp test names the Fed zero-coupon
  curve: its 10-year zero yield differs from H.15's par yield by a median 11.6 bp (zero and par yields differ by
  construction), the same curve's par yield by 9.2 bp. BoE vs OECD UK 10-year 6.5 bp; MoF vs OECD Japan 2.5 bp; EFFR vs SOFR 2 bp; CFTC longs
  equal open interest in 100% (legacy, disaggregated) and 99.7% (financial futures) of market-weeks. The ECB AAA
  curve sits a median 58 bp under the OECD euro-area 10-year, which averages all members: a different measure.
- **Not available or not used:** India's FBIL and RBI rates (captcha), China's Shibor (unreachable) and ChinaBond
  curve (no terms of use found); financial-conditions indices for Japan, Canada and India (charts only); renminbi
  and rupee futures (not in CFTC reports); an OECD euro-area CLI (the Commission's sentiment indicator stands in).
  The Fed's Data Download Program, which serves H.15 and the SLOOS, retires its packages in March 2027.

## Licences and caveats

- **Yahoo** (indices, ETFs, futures, FX): personal research use only.
  - Never publish or redistribute raw series.
  - Index levels are price indices, except DAX and Ibovespa (total-return).
  - FX has gaps of up to about 19 months before 2006; use ECB official FX (`fx_official`) instead.
  - WTI −37.63 on 2020-04-20 is real.
- **Open data:**
  - **BIS:** cite the BIS. No Singapore or Taiwan.
  - **ECB:** credit the ECB and do not modify the statistics.
  - **World Bank (WGI, WDI, Pink Sheet):** CC BY 4.0. Freeze WGI vintages.
  - **Bank of Canada, BCB and Japan MoF:** official open data with attribution.
  - **IMF (Global Debt Database, WEO, Public Finances in Modern History):** free reuse with accurate
    attribution; commercial reuse needs IMF permission. WEO projections are dropped; its latest year can
    still be a staff estimate.
  - **EPU:** cite Baker, Bloom and Davis.
  - **OECD:** the licence page was unreadable (403); confirm before publishing.
- **Wikipedia text:** CC BY-SA 4.0. Wikidata: CC0, but crowd-edited; check recent entries.
- **Not used:**
  - FRED ICE BofA spreads: 3-year cap; reproduction prohibited.
  - ACLED: bars ML use.
  - Stooq: blocks scripts.
  - US Treasury CSV: the URL returned 404.
- **Company data (Yahoo):**
  - Survivorship: Yahoo's universe is today's listed companies. `equity delisted` adds 1,140 delisted
    companies from exchange files under their own symbols (`<ISO3>:<code>`):
    - China 343 (BaoStock, 1990+): close / preclose, the exchange's ex-rights reference.
    - Taiwan 183 (TWSE day files, 2004+): TWSE's own reference prices on ex-rights, ex-dividend and
      capital-reduction days (TWT49U, TWTAUU). FinMind's `spread` is close minus the previous close for most
      stocks, so it is not used for adjustment.
    - Brazil 613 (B3 COTAHIST, July 1994+) and Taiwan 1 (FinMind): raw prices, labelled Unadjusted and kept
      out of every aggregate.
    - On ex-rights days the adjusted returns match Yahoo on 91% (China, 211 days) and 88.5% (Taiwan, 15,568
      days) of days, against 23% and 2.8% for raw closes.
    - The delisting return itself (takeover cash, bankruptcy loss) is not in the data.
    - US exits (SEC Forms 25/15) are dates only. Delisted firms are merged for IND, CHN, TWN, BRA, NGA, RUS, IRN
      and PER (4,395 on 10 Dec 2026); other markets still miss theirs.
  - For China and Taiwan, Markets shows "All sectors (incl. delisted)" next to "All sectors (listed today)",
    so the survivorship gap is visible.
  - Markets' median is each month's cross-company median, compounded: not the median company's return over
    the window, and well below equal weight over long windows.
  - Yahoo pre-listing placeholder prices (a flat zero-volume price far from the first trade) are trimmed,
    and month-end rises above 10x are flagged.
  - Most non-US price histories start around 2000.
  - `Close` and `Adj Close` are rewritten after every split or dividend, so each file is replaced whole.
  - GBp, ZAc and ILA are converted to GBP, ZAR and ILS.
  - Sector is missing for about 1,150 LSE rows, mostly `0XXX.L` cross-listings.
  - Not on Yahoo: Abu Dhabi (ADX), Hanoi (HNX).
  - Yahoo throttles by IP. On 2026-12-02, three parallel workers (`equity prices --workers 3`) were 5× faster for
    the first ~15 minutes, then drew heavier throttling than one worker (about 35 against 115 companies a
    minute). Use one worker for long runs.
  - Price histories are flagged, not edited, when they have a >50% daily move that reverts within 5 days (bad
    tick or unadjusted split), mostly zero volume, or stale prices. Flagged companies stay in the stats but are
    left out of the Markets aggregates.
  - India comes from the Scraper lake (NSE, 2010 onward) spliced with NSE's own daily files for 1994-2010
    (`india-history`), 1,927 delisted companies included.
- **Gaps:**
  - No free policy rate or yields for Taiwan or Singapore.
  - Central government debt (IMF GDD): none for NLD, CHN or ARE (use `GGDEBT`); VNM ends 2021.
  - World Bank central government balance (`FISCAL`): none for JPN, HKG, CHN or VNM (use `GGBAL`).
  - Long-run public debt (`PUBDEBT_LR`): definitions mix general and central government by country and era
    (Mauro et al.); none for SGP.
  - No EPU for NLD, CHE, EMU, TWN or HKG.
  - No BIS daily FX for VND (monthly from 1983 only).

## Extension layers (built 2026-12-03)

```bash
../venv/bin/python -m country_data bulk <job ...>        # raw downloads: sec_insider sec_fsds sec_13f esef gleif bis_fin
                                                          # bis_more cboe_vol cboe_more finra_short sfc_short twse_margin
                                                          # portwatch macro_history factors_more uncertainty benchmarks
../venv/bin/python -m country_data equity characteristics # monthly price-based characteristics + long-short checks
../venv/bin/python -m country_data scorecard              # country scorecard (10-rules format) + backtest
../venv/bin/python -m country_data compounders            # US consistent-compounder screen (SEC figures)
../venv/bin/python -m country_data fsds                   # SEC face-statement figures: check and fill companyfacts
../venv/bin/python -m country_data esef                   # EU/UK annual IFRS figures (ESEF), linked by LEI and name
../venv/bin/python -m country_data exchange sec-8k        # 8-K events: earnings release dates and timing
../venv/bin/python -m country_data exchange earnings-docs --workers 4 --worker K   # release texts, 8 req/s shared
../venv/bin/python -m country_data exchange insider       # SEC Forms 3/4/5 transactions and monthly aggregates
../venv/bin/python -m country_data exchange short         # FINRA monthly short share, SFC weekly positions
```

- **Characteristics** (all markets, monthly, prices up to each month end only): momentum 12-1 and 6-1, reversal,
  volatility, max return, skewness, 52-week high, zero-return days, Amihud (USD), Corwin-Schultz and Abdi-Ranaldo
  spreads, 36-month beta and idiosyncratic volatility. No historical size/value/turnover (no point-in-time share
  counts). Check: the US momentum long-short correlates 0.84 with Ken French's UMD (636 months). The long-short
  universe drops stocks with today's quality flag (computed over each stock's full history), so treat those
  portfolios as calculation checks, not tradable backtests.
- **Country scorecard**: growth plus the published "10 rules" (people, political cycle, billionaires (no free
  data), state, geography/trade, factories, inflation, currency, debt, hype), thresholds ours, year t dated
  30 June of t+1. Backtest vs official indices in INR: total score rank correlation +0.17 at 3 years (Newey-West
  t 2.6) and +0.23 at 5 years. In-sample, with today's data vintages, country list and group split; inflation and
  hype (as scored) point the wrong way and are left as specified. The political rule uses leader tenure from
  Wikidata.
- **US compounder screen**: 5-year mean and minimum ROE, revenue growth vs nominal GDP, growth volatility. ROE is
  kept as computed and flagged (`roe_check`) when book equity is small or negative; a flagged company can still
  pass the screen, so filter on `roe_check` when that matters.
- **New country layers**: BIS credit-to-GDP gaps, private credit, debt service ratios, real house prices and
  effective exchange rates; World Uncertainty Index, Geopolitical Risk, Trade Policy Uncertainty; Cboe volatility
  indices; extra World Bank indicators; Jorda-Schularick-Taylor long-run history from 1870 (CC BY-NC-SA); IMF
  PortWatch daily port calls, seaborne trade and chokepoint transits (2019+).
- **US disclosures**: insider transactions (2006+), 8-K earnings events (449k, Item 12 from 2003 and Item 2.02
  from 2004, timed before open / after close), the release texts (EX-99 exhibits, complete text; companies in
  today's universe, newest first), FINRA short volume (2018+). Earnings-call transcripts are not collected (no
  free licensed source).
- **Not built / blocked**: Brazil CVM fundamentals (403 to scripted requests), AQR and GMD (pages load links with
  JavaScript), JODI (download failure); Germany and Ireland are absent from filings.xbrl.org. UCDP now comes from
  its download centre (see country pairs).

### More layers (built 2026-12-03, afternoon)

```bash
../venv/bin/python -m country_data india                  # India from the Scraper lake (NSE bhavcopy 2010-, incl. delisted)
../venv/bin/python -m country_data dyads download|build   # country pairs for empirical game theory
../venv/bin/python -m country_data exchange twse-margin   # Taiwan margin trading 2001-
../venv/bin/python -m country_data exchange sec-13f       # 13F institutional ownership 2013Q2- (OpenFIGI CUSIP map)
../venv/bin/python -m country_data exchange earnings-docs --scope all ...   # release texts of every filer incl. delisted
../venv/bin/python -m country_data ml-panel               # training panel, one row per company-month
../venv/bin/python -m country_data ml canaries|run [--resume RUN]          # pre-registered model ladder
../dl-env/bin/python scripts/embed_earnings.py            # earnings-release embeddings (PyTorch environment)
```

- **India** (Scraper lake snapshot): 3,632 NSE stocks since 2010 incl. 836 delisted, adjusted with the lake's
  corporate-action factors (99.7% of daily returns within 0.5% of Yahoo's adjusted closes on a 330-stock check);
  Screener fundamentals with availability dates; shareholding pattern (promoter, FII, DII) on the Screen.
- **Country pairs** (`data/curated/dyads/`, licences in `SOURCES.csv`): alliances (ATOP 5.1, COW 4.1), militarised
  disputes (COW MIDs 4.03), interstate armed conflict (UCDP 26.1), UN General Assembly ideal points (Voeten,
  1946-2025, CC0), diplomatic exchange, defence cooperation, CEPII Gravity trade/agreements (1948-2021), IMF monthly
  bilateral trade (1960 to the latest month), per state COW NMC v7 capabilities (1816-2022) and UCDP conflicts and
  deaths. 36 states: the store's economies plus RUS UKR IRN PAK TUR PRK POL ARG EGY NGA QAT. Chat tool
  `country_pair_history`. Not collected: SIPRI dyadic arms register (its export needs the interactive tool),
  WTO disputes and Global Trade Alert (API keys), Global Sanctions Data Base (request form), GDELT (size).
- **Taiwan margin trading**: market and per-stock margin-purchase and short-sale balances, 2001-; short-to-margin
  ratio and 3-month margin change on the Screen.
- **13F institutional ownership**: holders, shares and USD value per security-quarter from original 13F-HR filings
  made within 47 days (point in time), unit errors corrected row by row, breadth and breadth change.
- **Military spending % GDP** (SIPRI via World Bank) now has full history (the all-countries API call returns only
  the latest year for that indicator; the single-country call is used as a fallback).
- **Model ladder** (`config/ml_prereg.toml`, committed before any fit, amendments dated): lock-box from 2024,
  held-out MEX SAU SGP SWE, annual expanding-window refits, zero / Huber OLS-3 / elastic net / LightGBM / MLP /
  average, rank IC as the primary metric, trial registry for the deflated Sharpe. Report:
  `../reports/Nonlinear and deep learning model plan.md`.
- **Environments**: `../venv` (Python 3.14: pandas, scikit-learn, LightGBM, XGBoost, CatBoost, statsmodels, arch,
  shap, optuna, hmmlearn, skfolio, linearmodels, DoubleML, PySR); `../dl-env` (Python 3.12 from conda-forge via
  `../tools/bin/micromamba`: PyTorch 2.15 CPU, transformers, sentence-transformers, gymnasium, stable-baselines3,
  DeepXDE, PyTorch Geometric). PyTorch has no Intel-Mac wheels on PyPI; use `device="cpu"` (Metal fails here).
