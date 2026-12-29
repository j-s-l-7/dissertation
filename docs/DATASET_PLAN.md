# Dataset plan: what "ready" means, how to get there, and when

Written 9 Dec 2026 from two planning passes (Fable agents: dataset requirements; collection operations). It covers
**dataset readiness only**. Analysis, scoring, outcomes and validation come after collection is complete (user, 9 Dec).
Status lines updated 15 Dec 2026. The plan is committed with the code to the public GitHub repository (the user's
choice, 15 Dec); the data is not.

## 1. Scope (set by the user, 9 Dec 2026)

| Track | What | Coverage |
|---|---|---|
| A | Country macro | Every economy each source publishes (~220), longest history |
| B | Company prices | Every economy with a stock exchange, including delisted companies where a free primary source has them |
| B | Company filings | Every country whose filings are accessible. **Excluded:** Pakistan, plus the US State Sponsors of Terrorism list (Cuba, Iran, North Korea, Syria). Iran's exchange prices stay. |
| C | Macro-investing database, the kind a global-macro hedge fund keeps | Rates and curves, FX, commodities, equity indices and valuations, credit, volatility, positioning and flows, macro activity, point-in-time vintages |

**Standing rules**
- Primary quantitative sources only, with no Wikipedia of any kind.
- Every Yahoo-only layer needs an independent second source, cross-checked.
- One client per host:
  - one Yahoo client;
  - SEC at 9.5 req/s or less in total.
- Never work around a bot check or block.
- No pip installs without the user's OK.
- Atomic writes (temp file, then rename).
- Resumable downloads.
- Tiers:
  - **CORE:** the dataset is not ready without it.
  - **EXTEND:** adds breadth or depth.
  - **SKIP:** no free primary source, or the rules forbid it. SKIP items are recorded in `config/known_issues.toml`.

## 2. Where things stand (9 Dec, 16:00)

**Series.** 14.6k stored for 220 economies.
- 4,028 series lag only because their source publishes late (IMF, World Bank, JST, PortWatch). They are not failures.
- 1,032 are unavailable at source.

**Companies**
- Prices for 48 markets:
  - Yahoo: 42 markets, about 44k symbols.
  - India: the NSE file, 4,723 companies including 1,927 delisted.
  - Exchange end-of-day files: RUS, PHL, IRN, PER, NGA, 2,827 companies.
- Delisted companies are merged for IND, CHN, TWN, BRA, NGA, RUS, IRN and PER.
- Second sources for stock prices, as the share of daily returns that match:

  | Market | Second source | Match |
  |---|---|---|
  | USA | Nasdaq | 99.5% |
  | TWN | TWSE | 99.99% |
  | BRA | B3 | 99.4% |
  | IND | NSE | 99.7% |

**Filings**
- SEC XBRL facts: 17.8M.
- SEC earnings releases.
- ESEF: 14,337 downloaded (9 Dec); all years parsed by 15 Dec (see Track B below).
- SEC 6-K reports: 88k of 513k on 9 Dec; complete on 14 Dec (512,515; 183 failed twice).

**Done on 9 Dec**
- Nigeria's All-Share Index from the CBN bulletin, 1985 onward.
- BIS narrow real effective exchange rates: 27 economies from 1964.
- New catalogue rows (all economies):
  - World Bank real and PPP GDP per head, Gini and annual REER. Rows only: the data arrives with the next refresh.
  - IMF WEO core indicators. These give a second source for the World Bank rows and Taiwan's first macro series.
  - World Bank income-group history, 1987–2023.
- Daily refresh now uses one Yahoo job. Three parallel clients had been throttled since about 6 Dec; one client stored 193 of 193.
- The completion page now counts the exchange-built markets.

## 3. Gaps, sources and effort

**Track A: country macro**

| Gap | Source and method | Size | Tier |
|---|---|---|---|
| World Bank real and PPP GDP per head, Gini, annual REER | Catalogue rows added 9 Dec. Fetch with the next refresh, or by hand. | ~5 MB | CORE |
| REER for economies outside the BIS baskets | Bilateral real rate vs USD derived from stored BIS FX and IMF CPI | 0 | CORE |
| Crisis dates beyond JST's 18 countries | IMF systemic banking crises database; Bank of Canada–Bank of England sovereign default database; currency crashes and high-inflation episodes derived from stored data | ~2 MB | CORE |
| Income group for data year 2024 | A newer OGHIST edition: the World Bank catalogue answered 429 on 9 Dec, so retry later | <1 MB | CORE |
| Taiwan national-accounts shares and working-age population | DGBAS (probe first) | <10 MB | EXTEND |
| Leader tenure and party history (Wikidata copy excluded) | Database of Political Institutions (IDB) | 5–15 MB | EXTEND, needs the user's OK |
| WEO forecast vintages ("expectations") | `weohistorical.xlsx`: the IMF answers 404 to scripts, so download it by hand | few MB | EXTEND, user |
| Median age | Derived from World Bank age bands | 0 | EXTEND |
| Billionaire wealth, sovereign ratings, governance before 1996 | No free primary source | — | SKIP |

**Track B: company prices**

| Gap | Source and method | Size | Tier |
|---|---|---|---|
| Markets beyond the current 48 | Count them first with World Bank `CM.MKT.LDOM.NO`. Find symbols with the FinanceDatabase per-exchange CSVs (directory only: they derive from Yahoo), then `universe probe`, then the single Yahoo client. | ~150 MB per 1,000 symbols, about 1 h per market | CORE |
| Weekly Yahoo refresh re-downloads every full history (`equity.py` `period="max"`) | Make it incremental: re-fetch a whole history only when a split or dividend appears. Due before Sun 13 Dec 07:00. | saves ~6 GB a week | CORE |
| Korea: second source and delisted companies | KRX via pykrx (installed; needs the user's OK; probe first) | 1–2 GB | CORE |
| Singapore: second source and delisted companies | SGX `links.sgx.com/1.0.0/securities-historical/<n>/SESprice.dat`: keyless, daily from 2001 or earlier, every security including delisted ones. Record numbers are not in date order, so map record → date first. | ≤1.2 GB | CORE |
| Rebuild and verify across all markets | `equity build` + `verify` (coverage lists 31 of 48 markets) | 0 | CORE |
| Sector, share counts and earnings dates are Yahoo-only outside IND and USA | NSE industry, SEC SIC, TWSE codes, JPX 33 sectors, KRX industry; share counts from SEC dei, KRX, DART, EDINET | <10 MB | EXTEND |
| KAZ, MAR, LUX (parked) | Retry the probes | — | EXTEND |
| India BSE-only listings | BSE bhavcopy archive (probe; may be bot-protected) | ~1.3 GB | EXTEND |
| Stock-level second source for JPN, HKG, CAN, GBR, AUS, DEU, FRA; US delisted prices | No free primary source. Fall back to a monthly check against the OECD or IMF index (documented as a substitute). | — | SKIP |
| PAK prices | PSX blocks scripts (HTTP 462) | — | SKIP |

**Track B: filings** (structured data first, then market capitalisation per GB)

| # | Market | Source | Structured? | Size | Tier |
|---|---|---|---|---|---|
| 1 | USA and foreign filers | SEC companyfacts / FSDS | XBRL | stored | CORE, done |
| 2 | IND | Screener lake, FY2015 onward (`yf-*` rows excluded) | yes | stored | CORE, done |
| 3 | EU, EEA and UK | ESEF: all 17,628 non-Ukrainian filings with xBRL-JSON stored (11 Dec; 604 needed a second pass) and parsed: 92,892 facts, 3,961 entities, 1,830 linked to a symbol after the 15 Dec re-parse filled the GLEIF name batch that failed on 11 Dec. 29 Dec: 17,673 filings, 3,961 entities, 2,426 linked (61%; the checklist wants 80%, but most of the rest are not listed companies). | xBRL-JSON | stored | CORE, parsed |
| 4 | TWN | MOPS bulk zips, one a quarter, 2013Q1–2026Q3: all 55 stored 11 Dec (4 GB): XBRL instances to 2018Q4, inline XBRL from 2019Q1, 1,500–2,750 reports a quarter. Read into tables on 15 Dec (`exchange twse-xbrl`, `country_data/filings/twse_xbrl.py`): 115,671 reports, none failed, 54.4 million facts; Assets = Liabilities + Equity in 115,528 of 115,533. Linked to price symbols on 16 Dec (`exchange/TWN/xbrl_links.parquet`: 2,366 of 3,204 codes). | XBRL, iXBRL | 4 GB raw, 0.3 GB tables | CORE, done |
| 5 | KOR | OpenDART | structured | 1–2 GB | CORE, needs a key |
| 6 | CHN | BaoStock financials (approved 10 Dec): profit table complete for 2026Q1–Q3, 2025Q4 partial. BaoStock blacklisted the connection on 10 Dec at about 21:18 (error 10001011; known issue src-baostock-blacklist), so it is not called again until the user has the block lifted. Primary alternative: CNINFO (documents). | vendor-compiled | <0.5 GB | CORE, blocked |
| 7 | JPN | EDINET annual reports (CSV variant) | XBRL/CSV | 10–20 GB | CORE, needs a key |
| 8 | IND FY2012–14 | Annual-report PDFs already on disk (1,235 / 1,668 / 1,643) | PDF → table | 0 (2–3 days of CPU) | EXTEND |
| 9 | GBR before ESEF | Companies House iXBRL | iXBRL | per probe | EXTEND, needs a key |
| 10 | 6-K reports | SEC | text | 6.4 GB | EXTEND, done 14 Dec: 512,515 of 512,698 (183 failed in two passes) |
| 11 | HKG | HKEXnews results announcements (final, then interim) for the HKG universe, newest first; about a seventh of an annual report's size (Mar 2024: 1,779 final-results PDFs, 1.6 GB). Stops at 25 GB free disk. Figures still to extract. Started 10 Dec, stopped by hand the same evening during connection drops (80 index files stored). Asked for by the user on 28 Dec: the 500 largest companies first (96% of the market's value, 10.8 GB, 9 hours at one report every 2.7 s), never on a phone's hotspot. | PDF only | up to ~45 GB | EXTEND, queued |
| — | AUS, ZAF, MYS, THA, IDN; KOR via KRX | Probed 10 Dec: Bursa, IDX and JSE behind Cloudflare, SET behind Incapsula, ASX documents behind a terms page, KRX 403 (known issues src-*) | — | — | SKIP |
| — | BRA (CVM 403), CAN (SEDAR+ terms) | Blocked; SEC 20-F/40-F covers cross-listed firms | — | — | SKIP |

**Track C: macro-investing database**

| Class | Gap | Keyless primary source | Size | Tier |
|---|---|---|---|---|
| Rates | Overnight rates; India 91-day T-bill | NY Fed (SOFR, EFFR), ECB (€STR), BoE (SONIA), BoJ (TONA), RBI DBIE | <5 MB | CORE |
| Rates | Government curves 2/5/10/30y | Fed H.15 and the Fed zero-coupon curve; ECB, MoF and BoC tenors; BoE curve files; FBIL/RBI (probe) | 30–60 MB | CORE |
| Rates | Real yields and breakevens | Fed TIPS curve; BoE real and implied-inflation curves | ~10 MB | CORE |
| Rates | Sovereign spreads beyond 29 economies | IMF `YLD_GOVT` (stored) | 0 | CORE |
| Rates | Decision dates | Derived from BIS daily rate changes | 0 | EXTEND |
| FX | Carry | Derived from short-rate differentials | 0 | CORE |
| Equity | Sector valuations, earnings, breadth | Built bottom-up from Track B | 0 | CORE |
| Credit | Excess bond premium; lending surveys | Fed EBP file; Fed SLOOS; ECB bank lending survey | <3 MB | CORE |
| Credit | Bank flows, dollar liquidity, debt issuance | BIS LBS, CBS, GLI and DEBT_SEC2 files already on disk (catalogue rows) | 0 | CORE |
| Macro | Retail sales; leading and confidence indicators (official substitute for PMIs) | IMF/OECD SDMX (OECD allows 20–60 calls an hour, so batch) | ~7 MB | CORE |
| Macro | Financial conditions | Chicago Fed NFCI; ECB CISS | <2 MB | CORE |
| Macro | Nowcasts | GDPNow; NY Fed Staff Nowcast | <1 MB | EXTEND |
| Flows | Positioning | CFTC Commitments of Traders: annual zip files, legacy from 1986, financial and disaggregated from 2006 | 40–80 MB | CORE |
| Flows | Balance of payments | IMF BOP via `imfsdmx` | 10–30 MB | CORE |
| Flows | TIC | Treasury TIC files (probe) | small | EXTEND |
| Point in time | Data vintages | Philadelphia Fed real-time data set; OECD revisions database. ALFRED only if FRED's terms are accepted. | 10–20 MB | CORE |
| Commodities | Energy contracts 1–4 and inventories | EIA bulk files | ~70 MB | EXTEND |

**Already stored for Track C:** policy rates, 10-year yields, BIS FX and EER, 12 commodity futures and the Pink Sheet, 79 equity indices, the VIX family, IMF macro.

**SKIP (no free primary source):** OIS term curves, CDS, EMBI, FX forwards and implied volatility, MOVE, commodity futures curves and LME stocks, MSCI valuations, IG/HY spreads, PMIs, surprise indices, EPFR.

**Track C status, 12 Dec.** `scripts/reports/track_c_score.py` scores every CORE item above, plus the classes already
stored, for the seven economies of the section 6 checklist, counting only current series: 44% for the catalogue as
committed before this work, 90.5% on 12 Dec (118.5 of 131 scored cells), 88.4% if the three exclusions not yet
checked at source (FCI for Japan and India, India's real yields) count as missing. Cells with no free primary
source are left out and named in known issues. README, "Macro-investing
database (Track C)", lists the series and sources. Done: overnight rates, curves, US/UK/Canada real yields and
breakevens, EBP/GZ, SLOOS, ECB and BoC lending surveys, NFCI and CISS, OECD cycle indicators and Commission
sentiment, carry, CFTC positioning (three reports, longs = shorts checked), IMF/ECB balance of payments, BIS bank
flows and international debt, equity breadth (48 markets), US valuation (Shiller), vintages (Philadelphia Fed;
OECD editions for 21 economies). 10-year checks: Fed zero-coupon vs H.15 par 11.6 bp (zero and par differ by construction), Fed par vs H.15 9.2 bp, H.15 vs OECD 0.2 bp.
Still open: euro-area and Japanese real yields; UK (BoE Credit Conditions Survey) and Japanese (BoJ SLOS) lending
surveys; valuations outside the US; China's retail sales; euro-area international debt securities; India's and
China's daily overnight rates (blocked).

**Track C status, 15 Dec.** The user approved ChinaBond: China's government curve, 3 months to 50 years, month ends
from 2006 (`CHN.YLD.<tenor>_CB`). Score: 118.5 of 131 cells = 90.5% (88.4% counting the three unchecked exclusions as missing) on 15 Dec
at 22:30; China's curve cell is now full. Stale cells: the US zero-coupon and TIPS curves (the Fed's file ends 4 Dec),
UK carry (the OECD UK 3-month rate stops in Feb 2026), China's call rate, and the OECD business confidence of Canada
and India. Check: ChinaBond's 10-year equals the OECD China 10-year in all 154 overlapping months (median gap
0.01 bp, largest 0.53 bp).

**Track C status, 16 Dec.** Score 123.5 of 131 = 94.3% (92.9% cautious, 2 unchecked exclusions left) at 04:55. Added: euro-area 10-year real yield
and breakeven (`DEU.REAL.10Y`, `DEU.BEI.10Y`: Bundesbank yields by ISIN for the inflation-linked Bunds, interpolated
between the two linkers bracketing 10 years; the 2046 linker's yield computed from its clean price, a method that
reproduces the Bundesbank's 2033-linker yields to a median 0.000 pp); BoE Credit Conditions Survey (`GBR.CCS.*`,
2007Q2) and BoJ Senior Loan Officer Survey (`JPN.SLOS.*`, 2000, BoJ API database LA05); UK 3-month OIS
(`GBR.RATE.3M_OIS`, BoE OIS curve, 2009), which continues the UK carry after the OECD rate stops (gap at most 4 bp a
month, 2024-26); euro-area international debt securities (sum of the 21 members' BIS rows, 1997Q3); India's aggregate
earnings yield and P/E, bottom-up and point in time (`country_data/equity/valuation.py`, 2017-04 on, 97-100% of
market value). The Fed's curve files were current again (published 15 Dec 20:00 GMT). Left (7.5 cells): CHN and IND
overnight rates and the IND curve (blocked), JPN real yields, valuations for EMU, GBR, JPN, CAN and CHN, CHN and IND
lending surveys, CHN retail sales (NBS returns 403). Known issues: `src-nbs-waf`, `src-jpx-terms`,
`valuation-bottom-up-coverage`, `ind-lake-snapshot-stale`.

## 4. Execution order and timeline

Lanes run in parallel, one client per host. Dates assume the laptop stays **on mains power** and keys and approvals arrive by Fri 11 Dec.

| Step | Work | Bytes | When |
|---|---|---|---|
| Running | SEC 6-K reports → 13F (about 1 h) → retry sweeps; Nasdaq cross-check (its retry pass must run before Tue 15 Dec 15:00) | ~27 GB | 6-K finishes Thu 10 Dec 22:00 / Fri 11 Dec 20:30 / Sat 12 Dec 09:30 (good / typical / poor). Adding 13F, sweeps and verify: Fri 11 Dec 00:15 / Fri 11 Dec 22:45 / Sat 12 Dec 11:45. |
| 1 | Local work: equity build + verify for all markets; ESEF FY2023–25 parse; derived REER, carry and decision dates; BIS rows from files on disk; India PDF parse in the background | 0 | Thu 10 Dec |
| 2 | Small calls: World Bank exchange count and indicators, crisis databases, Fed, Chicago Fed, ECB, NY Fed, BoE, MoF, BoC, RBI | <20 MB | Thu 10 Dec |
| 3 | Files of 5–100 MB: H.15 and Fed curves, BoE curves, COT, IMF BOP, OECD indicators, Philadelphia Fed and OECD vintages, GLEIF | ~0.3 GB | Fri 11 Dec |
| 3b | Incremental weekly Yahoo refresh | saves 6 GB a week | before Sun 13 Dec 07:00 |
| 4 | Adapters of 0.1–2 GB: SGX, KRX*, TWSE XBRL, BaoStock*, OpenDART*; Yahoo markets beyond the 48 (one client, about 1 h per market) | ~5 GB | Sat 12 – Tue 15 Dec |
| 5 | GB-scale downloads: ESEF remainder, EDINET*, EIA | ~25 GB | Tue 15 – Fri 18 Dec |
| 6 | Checklists (section 6), known-issue screens, freeze | 0 | Fri 18 – Sat 19 Dec |
| 7 | EXTEND tail: India FY2012–14 PDFs, Companies House*, DGBAS, DPI*, HKEX/ASX documents, BSE bhavcopy | 30+ GB | to about Thu 24 Dec |

\* needs a key or the user's approval.

**Estimate:** CORE ready about Sat 19 Dec (range 17–22 Dec); EXTEND about Thu 24 Dec. About 120–130 working hours in total.

**Revised 15 Dec.** Steps 1–3 are done, and step 4 in part (Taiwan XBRL read; SGX, Korea and markets beyond the
48 not yet). The laptop slept more than 50 hours between 12 and 15 Dec (battery, and a 45 W charger that cannot
keep up with heavy jobs). The CORE work that needs no key (Singapore and Korea price sources, markets beyond
the 48, European matching, checklists and freeze) needs about a week on mains power: about 22–24 Dec. Items
that need a key (Japan, Korea) or an unblocked source (China) wait on the user.

The dates slip by the time lost to:
- laptop sleep or shutdowns on battery;
- missing keys or approvals;
- Claude usage limits (the weekly limit stopped work on 8 Dec).

## 5. Operating rules (from the operations review)

**Power**
- Keep the laptop on AC.
- On battery with the lid closed the Mac goes into clamshell sleep, and `caffeinate -i` cannot prevent it. Those were the "line outages" of 9 Dec, 00:40–04:00 and 13:10–15:05.
- The 7 and 8 Dec shutdowns were flat batteries.

**Yahoo on Sundays**
- The supervisor runs the daily and weekly blocks one after the other in a single loop.
- So the Sunday company-price refresh starts only after the daily refresh ends, and there is never more than one Yahoo client.

**Uplink**
- iPhone Personal Hotspot (Jio, Low Data Mode). The user confirmed on 9 Dec that the data allowance is more than enough.

**SEC**
- Budget-bound at night (8.9 req/s) and latency-bound by day (5 req/s).
- Adding workers does not help at night.
- Only one SEC job at a time:
  - 6-K;
  - 13F;
  - 8-K sweep (hard-coded at 8 req/s);
  - Sunday's weekly 13F.

**Hourly checks**
- `pmset -g batt` shows AC, and no new "Entering Sleep" in `pmset -g log`.
- 6-K files per hour and req/s. Targets: 8 or more at night, 5 or more by day.
- Error lines per worker log.
  - An HTTPError burst may be a 403.
  - Stop the SEC jobs and tell the user; never work around a block.

**Restarts**
- After a shutdown, start the supervisor again (README section 5): `nohup caffeinate -i scripts/ops/supervise.sh >/dev/null 2>&1 & disown`
  from `dissertation/`. It restarts the API and the viewer and runs any refresh that is due.
- ESEF, Taiwan, ChinaBond, 6-K and the 13F and Nasdaq chains are complete (15 Dec); nothing else needs relaunching.
- Filings jobs started 10 Dec, all resumable (stored files and quarters are skipped); from `dissertation/`, each as `nohup … & disown`:
  - `../venv/bin/python -m country_data bulk esef >> data/logs/bulk-esef.log 2>&1`, then `-m country_data esef` (parse);
  - `-m country_data bulk twse_xbrl >> data/logs/bulk-twse-xbrl.log 2>&1`;
  - `-m country_data bulk hkex >> data/logs/bulk-hkex.log 2>&1` (after Taiwan: one large download at a time);
  - `-m country_data exchange baostock-fin --workers 1 >> data/logs/baostock-fin.log 2>&1` (resumes within a quarter from its part files). Not while BaoStock's blacklist lasts.

**Sweeps**
- Worker loops restart only on a non-zero exit, so failed filings are never retried.
- Run a final sweep. A failure is permanent only when it fails in two sweeps at least an hour apart, with its status code recorded.

## 6. "Dataset ready" checklists

**All tracks**
- Completeness is stored versus published, from each source's first date. Gaps are recorded as "unavailable at source" with a reason.
- State the steady-state bytes per day.
- Freeze:
  - each dataset's rows, min/max date, `available_from` range, sha256 and config hash;
  - `retrieved_at` for every series.

**A**
- Every CORE indicator covers every economy its source publishes.
- Growth, World Bank vs WEO: per-country correlation ≥0.95 and median difference ≤0.5pp.
- CPI, World Bank vs IMF: correlation ≥0.98.
- REER, derived or WDI vs BIS: 12-month changes correlate ≥0.8.
- Private credit, BIS vs World Bank: correlation ≥0.8.
- The latest OGHIST year matches economies.toml.
- `available_from` lag per source: WGI about September of t+1; World Bank annual about July of t+1.
- New issues to register: WGI was biennial before 2002; GDP rebasings; TWN is absent from the World Bank.

**B**
- Every universe symbol has a price file or a recorded reason.
- Completion, coverage and verify span every market.
- Daily-return match ≥99% wherever a stock-level second source exists (USA, TWN, BRA, IND, plus KOR and SGP once added).
- Elsewhere, the company aggregate correlates ≥0.95 monthly with the OECD/IMF index (documented as a substitute).
- The delisted share is reported per market.
- Fundamentals coverage is reported per market-year.
- At least 80% of ESEF entities are linked to a symbol.
- `yf-*` rows are excluded, or agree ≥95% with the primary source.

**C**
- Every CORE row is stored for USA, the euro area, GBR, JPN, CAN, CHN and IND from the source's first date.
- The Fed zero-coupon, H.15 and OECD 10-year rates agree within a median 10 bp.
- In the COT data, longs equal shorts for every market-week.
- Every SKIP item is registered in `known_issues`.

## 7. Decisions waiting on the user
1. Keys: OpenDART (KOR), EDINET (JPN), Companies House (GBR before ESEF).
2. ~~May BaoStock financials and pykrx be used?~~ Approved 10 Dec. BaoStock financials running; KRX refuses scripts (403), so pykrx is unusable: Korea needs an OpenDART key (financials) and a KRX Open API key (prices).
3. Is the Database of Political Institutions acceptable for leader and party history?
4. FRED/ALFRED under FRED's terms, or the Philadelphia Fed and OECD vintages only?
5. The WEO historical forecasts file: download it by hand in a browser (scripts get 404)?
6. Full Disk Access for launchd (scheduling only; no effect on collection time). ~~Pushing the local commits~~:
   decided 15 Dec, push to the public repository.
7. ~~ChinaBond's curve (no terms of use found)?~~ Approved 15 Dec.
8. Hong Kong: restart the HKEXnews download (about 25 GB of PDFs)?
9. Re-classify the 17 markets added on 8 Dec (changes the panel the model plan was built on)?
