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
| 1 | Broad indices; FX vs USD; official FX vs EUR; US-listed country ETFs (what NSE IX sells) | Yahoo, ECB |
| 2 | Sectors (ETFs where no free index history exists) | Yahoo |
| 3 | Commodities: daily futures; monthly Pink Sheet from 1960 | Yahoo, World Bank |
| 4 | Policy and 3-month rates; Brazil Selic daily | BIS, OECD, BCB |
| 5 | 10Y yields (monthly; daily for EA, Japan from 1974, Canada); spread vs US 10Y | OECD, ECB, Japan MoF, Bank of Canada |
| 6 | Governance (WGI); policy uncertainty (EPU); leader timelines; politics text as of each date | World Bank, EPU, Wikidata, Wikipedia |
| 7 | Geography indicators; capital and distance to New Delhi; geography text | World Bank, Wikidata, Wikipedia |
| 8 | Economy and demographics: population, age structure, GDP per capita, inflation, CA; government debt and balances (central from 1950, long-run public debt from 1800) | World Bank, IMF |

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
```

Dates are reference-period ends. A monthly value is dated on the last day of its month, and an annual
value on 31 Dec. They are not publication dates: OECD monthly data lags by weeks, and WGI for year Y
appears around September of Y+1. Add an `available_from` lag before any backtest.

## Viewer

- **Explore:**
  - Up to 8 series, one y-axis. Each series keeps its colour while selected.
  - Series can be rebased to 100 or shown as levels, and prices can be shown in INR or local currency.
  - Shows CAGR, volatility, drawdown, monthly-return correlations, a table view and CSV export.
- **Country profile:**
  - Access routes; capital and distance to New Delhi.
  - Latest values with a one-year change (click a row to plot it).
  - Leader timeline, Wikipedia politics text as of each date, and geography text.
- **Data quality:** every series with its source, licence and checks (non-positive values, staleness, gaps).

INR conversion uses Yahoo USD/INR, which starts in Dec 2003, and FX known on or before each date. Rates,
yields and indicators are never converted.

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
- **Gaps:**
  - No free policy rate or yields for Taiwan or Singapore.
  - Central government debt (IMF GDD): none for NLD, CHN or ARE (use `GGDEBT`); VNM ends 2021.
  - World Bank central government balance (`FISCAL`): none for JPN, HKG, CHN or VNM (use `GGBAL`).
  - Long-run public debt (`PUBDEBT_LR`): definitions mix general and central government by country and era
    (Mauro et al.); none for SGP.
  - No EPU for NLD, CHE, EMU, TWN or HKG.
