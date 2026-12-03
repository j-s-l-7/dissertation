# dissertation

This folder holds country-level market, rates, political, geographic and macro data for the countries a
resident Indian can reach through GIFT City (GIFT IFSC). It has three parts:

- `country_data/`: the scrapers and parquet store.
- `country_data/api.py`: a local FastAPI service.
- `frontend/`: a Next.js viewer for browsing and studying the data by hand. It is built the same way as
  the Rebirth Assistant frontend (Next 16, React 19, Tailwind v4, an `/api` backend).

Everything stays on this machine. Nothing is published, and Yahoo data is personal-use only.

## Run

```bash
cd dissertation
../venv/bin/python -m country_data run-all --parallel 18   # all scrapers at once (about 1-2 min)
../venv/bin/python -m country_data text wikipedia          # Wikipedia text, serial (about 20 min)
../venv/bin/python -m country_data serve                   # API on http://127.0.0.1:8000/api
cd frontend && npm run dev                                 # viewer on http://localhost:3000
```

Other commands:

```bash
../venv/bin/python -m country_data rank                    # country priority list
../venv/bin/python -m country_data fetch --stage 1         # one stage; or --layer fx_official; --country USA GBR
../venv/bin/python -m country_data text wikipedia          # politics/geography text (serial: Wikipedia returns 429 to parallel clients)
../venv/bin/python -m country_data status                  # what is stored
../venv/bin/python -m country_data equity universe         # company list per market (Yahoo screener)
../venv/bin/python -m country_data equity prices           # full daily price history per company (hours; resumable)
../venv/bin/python -m country_data equity sectors          # sector and industry per company
../venv/bin/python -m country_data equity classify         # security type, listing type, size (offline, seconds)
../venv/bin/python -m country_data equity delisted         # delisted companies from exchange files (China, Taiwan, Brazil)
../venv/bin/python -m country_data equity build            # company stats, monthly panels, market x sector, coverage
../venv/bin/python -m country_data exchange sec --workers 6   # US filers, delistings, XBRL facts, annual table (~10 min)
../venv/bin/python -m unittest discover -s tests -t .      # offline tests
```

Re-running is safe. New values overwrite stored ones on the same date, and each manifest counts how
many past values the source revised. Each series has its own metadata file, so parallel scrapers never
overwrite each other. After a run, `POST /api/reload` (or restarting `serve`) picks up new series.

## Scheduled refresh (macOS launchd)

`scripts/refresh.sh daily` runs all scrapers, and `scripts/refresh.sh weekly` runs the Wikipedia text.
The plists in `scripts/launchd/` schedule them for 07:00 IST every day (after the US close) and Sunday
08:00. launchd runs a missed slot when the Mac wakes; cron would skip it. Output goes to
`data/logs/scheduled-<mode>.log`.

```bash
cp scripts/launchd/*.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.dissertation.country-data.daily.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.dissertation.country-data.weekly.plist
launchctl kickstart gui/$(id -u)/com.dissertation.country-data.daily      # run once now to test
# remove: launchctl bootout gui/$(id -u)/com.dissertation.country-data.daily (and .weekly)
```

macOS protects `~/Desktop`. If the log shows "Operation not permitted", either give `/bin/zsh` Full Disk
Access (System Settings → Privacy & Security) or move the project out of Desktop.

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
| 9 | Company data: 37,644 listed equities in 25 markets (31,813 primary common stocks); full daily prices, dividends, splits; sector, industry, security type, listing type, size | Yahoo; rules in `classify.py` |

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
    - US exits (SEC Forms 25/15) are dates only; other markets still miss their delisted firms.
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
  - India is not loaded yet; it comes from the Scraper lake.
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
