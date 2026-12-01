# country_data

Country-level market, rates, political and geographic data for the countries a resident Indian can reach
through GIFT City (GIFT IFSC). Data is fetched in priority order and stored as parquet with a manifest
for every run.

## Run

```bash
cd dissertation
../venv/bin/python -m country_data rank                    # country priority list
../venv/bin/python -m country_data fetch --stage 1         # all countries, or --top 3, or --country USA GBR
../venv/bin/python -m country_data status                  # what is stored
../venv/bin/python -m unittest discover -s tests -t .      # offline tests
```

Re-running a stage is safe. New values overwrite stored ones on the same date, and the manifest counts
how many past values the source revised.

## Stages (fetch order)

| Stage | What | Sources |
|---|---|---|
| 1 | Broad indices + FX vs USD (and USD/INR) | Yahoo (yfinance) |
| 2 | Sectoral indices (sector ETFs where no free index history exists) | Yahoo |
| 3 | Commodities (global, fetched once) | Yahoo continuous futures, S&P GSCI |
| 4 | Policy rates, 3-month rates (monthly) | BIS WS_CBPOL, OECD DF_FINMARK |
| 5 | 10Y yields (monthly; euro-area daily), sovereign spread vs US 10Y | OECD, ECB, derived |
| 6 | Governance indicators (annual) + dated leader timelines | World Bank WGI, Wikidata |
| 7 | Geography indicators (annual) | World Bank WDI |

## Ranking

`config/countries.toml` sets the ranking as score = relevance × (6 − time_to_data).

- **relevance:** how much the market matters to Indians investing abroad via GIFT City.
- **time_to_data:** how hard it is to get all seven stages for free.
- **access tags:** `now`, `now_press` (press reports only), `announced`, `indirect`.

The evidence and circulars behind the ranking are in `../reports/GIFT City country data priority.md`.
IFSCA regulates GIFT IFSC and RBI's LRS governs the remittance. SEBI circulars cover only the IFSC-FPI
round trip and the onshore MF overseas cap.

## Layout

```
data/curated/series.parquet              one row per series: metadata, licence, quality
data/curated/obs/<layer>/<code>.parquet  (code, date, value): same shape as the Scraper lake's macro.series_daily
data/curated/events/leaders*.parquet     dated heads of government/state (+ a dated vintage per fetch)
data/manifests/<run>.json                per-run record: rows, date range, gaps, revisions, failures
```

Dates are reference-period ends: a monthly value is dated on the last day of the month it covers, and an
annual value on 31 Dec. They are not publication dates. OECD monthly data lags by weeks, and WGI for
year Y appears around September of Y+1. Add an `available_from` publication lag before any backtest.

## Licences and caveats

- **Yahoo** (stages 1–3): personal research use only. Never publish or redistribute the raw series.
  - Index levels are price indices, except DAX and Ibovespa, which are total-return by construction.
  - Sector ETFs use dividend-adjusted close. 1629.T uses unadjusted close because Yahoo's adjusted
    series for it is negative.
- **FX from Yahoo** has gaps of up to about 19 months in early years (BRL, TWD, CNY, IDR, HKD). Replace
  with an official FX source before using pre-2006 FX.
- **Commodity futures** are front-month continuous series with roll jumps. WTI's −37.63 on
  2020-04-20 is real.
- **BIS:** free with citation. Singapore and Taiwan are missing.
- **OECD:** the licence page was unreadable (403); confirm it before publishing. GBR 3M ends 2026-02,
  and Indonesian yields end 2024-12.
- **ECB:** credit the ECB and do not modify the statistics.
- **World Bank:** CC BY 4.0. WGI estimates are revised each release, so freeze a vintage and lag by a
  year before use as a feature.
- **Wikidata:** CC0, but crowd-edited. Check statements newer than your own knowledge, and expect
  uneven coverage per country.
- **Not used:**
  - FRED ICE BofA spreads: truncated to 3 years and reproduction prohibited.
  - ACLED: its terms bar ML use.
  - Stooq: blocks scripts.
- **Not built yet:**
  - Text summaries of political history and geographic advantage. These must be grounded on dated
    source revisions (Wikipedia `rvstart`) to avoid look-ahead.
  - EPU, GDELT and UCDP.
  - CEPII distances.
  - Daily national yields: Japan MoF, Bank of Canada, Bank of England, HKMA, BCB.
  - Taiwan and Singapore rates.
