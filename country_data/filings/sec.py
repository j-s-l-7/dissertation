"""US company data from SEC EDGAR bulk files (no key; a contact in the User-Agent is required by SEC).

  python -m country_data exchange sec

Downloads (to data/raw/sec/, about 3 GB, refreshed nightly by SEC):
  submissions.zip    every filer's profile and full filing history (companies that later delisted included)
  companyfacts.zip   every XBRL fact filed since 2009, with the date each was filed

Writes data/curated/equity/exchange/USA/:
  sec_companies.parquet   CIK, name, tickers, exchanges, SIC industry, state, fiscal year end, former names,
                          first/last filing, counts of annual reports
  sec_events.parquet      delisting and deregistration filings (Forms 25, 25-NSE, 15-12B, 15-12G, 15-15D)
  sec_facts.parquet       a curated set of financial facts; `filed` is when the number became public, so it can
                          be used without look-ahead
The contact comes from config/local.toml (git-ignored), never from the code.
"""
from __future__ import annotations

import json
import re
import tomllib
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute  # noqa: F401  (pa.compute)
import pyarrow.parquet as pq
import requests

from country_data.equity.prices import equity_dir
from country_data.core import paths

CONFIG = paths.LOCAL_SETTINGS
BULK = {"submissions.zip": "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip",
        "companyfacts.zip": "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"}
EVENT_FORMS = {"25", "25-NSE", "15-12B", "15-12G", "15-15D", "15F-12B", "15F-12G"}
ANNUAL = {"10-K", "20-F", "40-F"}
CONCEPTS = {
    "us-gaap": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "GrossProfit",
                "OperatingIncomeLoss", "NetIncomeLoss", "IncomeTaxExpenseBenefit", "InterestExpense",
                "ResearchAndDevelopmentExpense", "EarningsPerShareBasic", "EarningsPerShareDiluted", "Assets",
                "Liabilities", "StockholdersEquity", "CashAndCashEquivalentsAtCarryingValue", "LongTermDebt",
                "LongTermDebtNoncurrent", "NetCashProvidedByUsedInOperatingActivities",
                "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsOfDividends", "PaymentsOfDividendsCommonStock",
                "CommonStockSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic",
                "WeightedAverageNumberOfDilutedSharesOutstanding"],
    "dei": ["EntityCommonStockSharesOutstanding", "EntityPublicFloat"],
    "ifrs-full": ["Revenue", "ProfitLoss", "ProfitLossAttributableToOwnersOfParent", "Assets", "Liabilities", "Equity",
                  "CashAndCashEquivalents", "BasicEarningsPerShare"],
}


def local_setting(key: str) -> str | None:
    """A value from config/local.toml (git-ignored), or None."""
    return tomllib.loads(CONFIG.read_text()).get(key) if CONFIG.exists() else None


def user_agent() -> str:
    contact = tomllib.loads(CONFIG.read_text()).get("sec_contact") if CONFIG.exists() else None
    if not contact:
        raise RuntimeError("SEC needs a contact: put sec_contact = \"...\" in config/local.toml")
    return f"dissertation-research {contact}"


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "sec"


def out_dir(root: Path) -> Path:
    return equity_dir(root) / "exchange" / "USA"


def download(root: Path, name: str, log=print, max_age_days: float = 7) -> Path:
    """Fetch a bulk file unless a copy younger than `max_age_days` is already on disk, or the network is a phone's hotspot
    (then the older copy is used)."""
    import time
    from country_data.equity.exchanges import download_resume, on_hotspot
    path = raw_dir(root) / name
    if path.exists():
        age = (time.time() - path.stat().st_mtime) / 86400
        if age < max_age_days or on_hotspot():
            log(f"SEC {name}: using the copy on disk ({path.stat().st_size / 1e9:.2f} GB, {age:.0f} days old)")
            return path
    path = download_resume(BULK[name], path, {"User-Agent": user_agent()}, log=log)
    log(f"SEC {name}: {path.stat().st_size / 1e9:.2f} GB")
    return path


def _filings(block: dict) -> pd.DataFrame:
    return pd.DataFrame({k: block.get(k, []) for k in ("form", "filingDate", "reportDate", "accessionNumber")})


def parse_submissions(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One row per filer plus its delisting/deregistration filings. Older filings sit in *-submissions-NNN.json."""
    profiles, filings = {}, []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
            j = json.loads(z.read(name))
            cik = name[3:13] if name.startswith("CIK") else None
            if "-submissions-" in name:
                f = _filings(j)
            else:
                profiles[cik] = {
                    "cik": cik, "name": j.get("name"), "tickers": ",".join(j.get("tickers") or []),
                    "exchanges": ",".join(x or "" for x in (j.get("exchanges") or [])), "sic": j.get("sic"),
                    "sic_description": j.get("sicDescription"), "category": j.get("category"),
                    "state_of_incorporation": j.get("stateOfIncorporation"), "fiscal_year_end": j.get("fiscalYearEnd"),
                    "entity_type": j.get("entityType"),
                    "former_names": "; ".join(x.get("name", "") for x in (j.get("formerNames") or [])),
                }
                f = _filings(j.get("filings", {}).get("recent", {}))
            if len(f):
                filings.append(f.assign(cik=cik))
    fl = pd.concat(filings, ignore_index=True) if filings else pd.DataFrame(columns=["cik", "form", "filingDate"])
    g = fl.groupby("cik")
    agg = pd.DataFrame({"first_filing": g["filingDate"].min(), "last_filing": g["filingDate"].max(),
                        "annual_reports": g["form"].apply(lambda s: int(s.isin(ANNUAL).sum()))})
    companies = pd.DataFrame(profiles.values()).join(agg, on="cik")
    events = fl[fl["form"].isin(EVENT_FORMS)].rename(columns={"filingDate": "filed"})
    return companies, events


FACT_SCHEMA = pa.schema([("cik", pa.string()), ("taxonomy", pa.string()), ("concept", pa.string()),
                         ("unit", pa.string()), ("start", pa.string()), ("end", pa.string()), ("val", pa.float64()),
                         ("fy", pa.int32()), ("fp", pa.string()), ("form", pa.string()), ("filed", pa.string()),
                         ("frame", pa.string())])


def _num(x):
    """Facts mix integers and decimals, and a few integers exceed 2**53; store them all as float64."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _json_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        return [n for n in z.namelist() if n.endswith(".json")]


def _facts_table(path: Path, names: list[str]) -> pa.Table:
    cols = {f.name: [] for f in FACT_SCHEMA}
    with zipfile.ZipFile(path) as z:
        for name in names:
            j = json.loads(z.read(name))
            cik = str(j.get("cik", "")).zfill(10)
            facts = j.get("facts", {})
            for tax, concepts in CONCEPTS.items():
                for concept in concepts:
                    item = facts.get(tax, {}).get(concept)
                    if not item:
                        continue
                    for unit, vals in item.get("units", {}).items():
                        for v in vals:
                            fy = v.get("fy")
                            for k, x in (("cik", cik), ("taxonomy", tax), ("concept", concept), ("unit", unit),
                                         ("start", v.get("start")), ("end", v.get("end")), ("val", _num(v.get("val"))),
                                         ("fy", fy if isinstance(fy, int) else None), ("fp", v.get("fp")),
                                         ("form", v.get("form")), ("filed", v.get("filed")), ("frame", v.get("frame"))):
                                cols[k].append(x)
    return pa.Table.from_pydict(cols, schema=FACT_SCHEMA)


def parse_facts(path: Path) -> pd.DataFrame:
    """Curated XBRL facts for every filer: cik, taxonomy, concept, unit, start, end, val, fy, fp, form, filed."""
    return _facts_table(path, _json_names(path)).to_pandas()


def _facts_part(job: tuple) -> int:
    path, names, out = job
    t = _facts_table(Path(path), names)
    pq.write_table(t, out)
    return t.num_rows


def write_facts(path: Path, out: Path, workers: int = 6, chunks: int = 64, log=print) -> int:
    """Parse companyfacts.zip in `workers` processes (one chunk of filers each), then merge into one parquet file."""
    from concurrent.futures import ProcessPoolExecutor, as_completed
    names = _json_names(path)
    parts = out.with_name(out.stem + "_parts")
    parts.mkdir(parents=True, exist_ok=True)
    jobs = [(str(path), names[i::chunks], str(parts / f"part-{i:03d}.parquet")) for i in range(chunks)]
    done = 0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for f in as_completed([ex.submit(_facts_part, j) for j in jobs]):
            f.result()
            done += 1
            if done % 8 == 0 or done == chunks:
                log(f"SEC facts: {done}/{chunks} chunks parsed")
    rows = 0
    tmp = out.with_suffix(".parquet.tmp")
    with pq.ParquetWriter(tmp, FACT_SCHEMA) as w:
        for _, _, part in jobs:
            t = pq.read_table(part)
            rows += t.num_rows
            w.write_table(t)
    tmp.replace(out)
    for _, _, part in jobs:
        Path(part).unlink()
    parts.rmdir()
    return rows


def run(root: Path, workers: int = 6, log=print) -> dict:
    out = out_dir(root)
    out.mkdir(parents=True, exist_ok=True)
    sub = download(root, "submissions.zip", log)
    comp_path = out / "sec_companies.parquet"
    if comp_path.exists() and comp_path.stat().st_mtime > sub.stat().st_mtime:
        companies, events = pd.read_parquet(comp_path), pd.read_parquet(out / "sec_events.parquet")
        log("SEC submissions: already parsed from this download")
    else:
        companies, events = parse_submissions(sub)
        companies.to_parquet(comp_path, index=False)
        events.to_parquet(out / "sec_events.parquet", index=False)
    log(f"SEC: {len(companies):,} filers, {len(events):,} delisting/deregistration filings")
    facts_zip = download(root, "companyfacts.zip", log)
    n = write_facts(facts_zip, out / "sec_facts.parquet", workers=workers, log=log)
    ciks = pq.read_table(out / "sec_facts.parquet", columns=["cik"]).column("cik")
    log(f"SEC: {n:,} financial facts from {len(pa.compute.unique(ciks)):,} filers")
    annual(root, log=log)
    return {"companies": len(companies), "events": len(events), "facts": n}


# ---------------------------------------------------------------- compact annual table

METRICS = {  # metric -> concepts in order of preference; "D" = flow over the fiscal year, "I" = balance at year end
    "revenue": ("D", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "Revenue"]),
    "gross_profit": ("D", ["GrossProfit"]),
    "operating_income": ("D", ["OperatingIncomeLoss"]),
    "net_income": ("D", ["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"]),
    "eps_diluted": ("D", ["EarningsPerShareDiluted", "EarningsPerShareBasic", "BasicEarningsPerShare"]),
    "operating_cash_flow": ("D", ["NetCashProvidedByUsedInOperatingActivities"]),
    "capex": ("D", ["PaymentsToAcquirePropertyPlantAndEquipment"]),
    "dividends_paid": ("D", ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"]),
    "rnd": ("D", ["ResearchAndDevelopmentExpense"]),
    "total_assets": ("I", ["Assets"]),
    "total_liabilities": ("I", ["Liabilities"]),
    "equity": ("I", ["StockholdersEquity", "Equity"]),
    "cash": ("I", ["CashAndCashEquivalentsAtCarryingValue", "CashAndCashEquivalents"]),
    "long_term_debt": ("I", ["LongTermDebtNoncurrent", "LongTermDebt"]),
}
ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A", "10-KT"}


def annual(root: Path, log=print) -> pd.DataFrame:
    """One row per company x metric x fiscal year end, as first filed (point in time: `filed` is when the number
    became public; later restatements are ignored). Writes exchange/USA/sec_annual.parquet."""
    import pyarrow.dataset as ds
    out = out_dir(root)
    concepts = sorted({c for _, cs in METRICS.values() for c in cs})
    t = ds.dataset(out / "sec_facts.parquet").to_table(
        columns=["cik", "concept", "unit", "start", "end", "val", "fy", "form", "filed"],
        filter=(ds.field("concept").isin(concepts)) & (ds.field("form").isin(sorted(ANNUAL_FORMS))))
    f = t.to_pandas()
    end, start = pd.to_datetime(f["end"], errors="coerce"), pd.to_datetime(f["start"], errors="coerce")
    days = (end - start).dt.days
    rows = []
    for metric, (kind, cs) in METRICS.items():
        m = f[f["concept"].isin(cs)]
        span = days.loc[m.index]
        m = m[span.between(350, 380)] if kind == "D" else m[span.isna()]
        if m.empty:
            continue
        pref = {c: i for i, c in enumerate(cs)}
        m = m.assign(_p=m["concept"].map(pref)).sort_values(["cik", "end", "_p", "filed"])
        m = m.groupby(["cik", "end"], as_index=False).first()  # preferred concept, first filing
        rows.append(m.assign(metric=metric)[["cik", "metric", "end", "val", "unit", "concept", "form", "filed"]])
    a = pd.concat(rows, ignore_index=True)
    a.to_parquet(out / "sec_annual.parquet", index=False)
    log(f"SEC annual: {len(a):,} company x metric x year rows, {a['cik'].nunique():,} companies")
    return a


def ticker_ciks(root: Path) -> dict[str, str]:
    """Current ticker -> CIK from the submissions profiles (SEC lists tickers only for companies still trading)."""
    co = pd.read_parquet(out_dir(root) / "sec_companies.parquet", columns=["cik", "tickers"])
    out = {}
    for cik, tickers in zip(co["cik"], co["tickers"]):
        for t in (tickers or "").split(","):
            if t:
                out.setdefault(t.upper(), cik)
    return out


# ---------------------------------------------------------------- 8-K events (earnings release dates)

EIGHT_K_SCHEMA = pa.schema([("cik", pa.string()), ("accession", pa.string()), ("form", pa.string()),
                            ("filed", pa.string()), ("accepted", pa.string()), ("items", pa.string())])


def _8k_part(job: tuple) -> int:
    path, names, out = job
    cols = {f.name: [] for f in EIGHT_K_SCHEMA}
    with zipfile.ZipFile(path) as z:
        for name in names:
            j = json.loads(z.read(name))
            block = j if "-submissions-" in name else j.get("filings", {}).get("recent", {})
            forms = block.get("form") or []
            for i, form in enumerate(forms):
                if form not in ("8-K", "8-K/A"):
                    continue
                cols["cik"].append(name[3:13])
                cols["form"].append(form)
                for k, src in (("accession", "accessionNumber"), ("filed", "filingDate"),
                               ("accepted", "acceptanceDateTime"), ("items", "items")):
                    v = block.get(src) or []
                    cols[k].append(v[i] if i < len(v) else None)
    t = pa.Table.from_pydict(cols, schema=EIGHT_K_SCHEMA)
    pq.write_table(t, out)
    return t.num_rows


def earnings_events(k8: pd.DataFrame) -> pd.DataFrame:
    """8-K earnings releases (Item 2.02, or Item 12 before 23 Aug 2004), timed in New York: a release accepted before 09:30
    reaches the market that day, one after 16:00 the next weekday. `event_day` is that first trading day (weekends
    skipped; exchange holidays are not, so a holiday event day rolls to the next priced day downstream)."""
    codes = k8["items"].fillna("").str.split(",").apply(lambda x: {s.strip() for s in x})
    # Item 2.02 from 23 Aug 2004; before that, Item 12 "Results of Operations and Financial Condition" (Mar 2003+)
    e = k8[codes.apply(lambda c: "2.02" in c) | (codes.apply(lambda c: "12" in c) & (k8["filed"] < "2004-08-23"))].copy()
    e["item"] = codes.loc[e.index].apply(lambda c: "2.02" if "2.02" in c else "12")
    ts = pd.to_datetime(e["accepted"], utc=True, errors="coerce").dt.tz_convert("America/New_York")
    hm = ts.dt.hour * 60 + ts.dt.minute
    e["accepted_et"] = ts.dt.strftime("%Y-%m-%d %H:%M")
    e["timing"] = np.select([hm < 570, hm >= 960], ["before open", "after close"], "during trading")
    day = ts.dt.tz_localize(None).dt.normalize()
    day = day.where(e["timing"] != "after close", day + pd.offsets.BDay(1))
    e["event_day"] = (day + pd.offsets.BDay(0)).dt.date  # a weekend acceptance rolls to Monday
    return e.drop(columns=["items"])


def write_8k(root: Path, workers: int = 6, chunks: int = 48, log=print) -> pd.DataFrame:
    from concurrent.futures import ProcessPoolExecutor
    path = raw_dir(root) / "submissions.zip"
    names = _json_names(path)
    out = out_dir(root)
    parts = out / "sec_8k_parts"
    parts.mkdir(parents=True, exist_ok=True)
    jobs = [(str(path), names[i::chunks], str(parts / f"part-{i:03d}.parquet")) for i in range(chunks)]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        n = sum(ex.map(_8k_part, jobs))
    k8 = pd.concat([pd.read_parquet(j[2]) for j in jobs], ignore_index=True).drop_duplicates("accession")
    for j in jobs:
        Path(j[2]).unlink()
    parts.rmdir()
    k8.to_parquet(out / "sec_8k.parquet", index=False)
    ev = earnings_events(k8)
    cik_to_ticker = {}
    for t, c in ticker_ciks(root).items():
        cik_to_ticker.setdefault(c, t)
    ev["ticker_now"] = ev["cik"].map(cik_to_ticker)
    ev.to_parquet(out / "sec_earnings_events.parquet", index=False)
    log(f"SEC 8-K: {len(k8):,} filings; {len(ev):,} earnings releases (Item 2.02) from {ev['cik'].nunique():,} "
        f"filers, {ev['filed'].min()} to {ev['filed'].max()}; timing {ev['timing'].value_counts().to_dict()}")
    return ev


def rebuild_events(root: Path, log=print) -> pd.DataFrame:
    """Earnings events again from the stored sec_8k.parquet (no re-parse of submissions.zip)."""
    out = out_dir(root)
    ev = earnings_events(pd.read_parquet(out / "sec_8k.parquet"))
    cik_to_ticker = {}
    for t, c in ticker_ciks(root).items():
        cik_to_ticker.setdefault(c, t)
    ev["ticker_now"] = ev["cik"].map(cik_to_ticker)
    ev.to_parquet(out / "sec_earnings_events.parquet", index=False)
    log(f"SEC earnings events: {len(ev):,} ({ev['item'].value_counts().to_dict()}), {ev['filed'].min()} to {ev['filed'].max()}")
    return ev


# ---------------------------------------------------------------- foreign private issuers (20-F, 40-F, 6-K)
# Non-US companies listed in the US file annual reports (20-F; 40-F for Canadians) and current reports (6-K: earnings
# releases, results presentations, often call transcripts) with the SEC: free, regulated, same format in every country.

FOREIGN_FORMS = {"20-F", "20-F/A", "40-F", "40-F/A", "6-K", "6-K/A"}
FOREIGN_SCHEMA = pa.schema([("cik", pa.string()), ("accession", pa.string()), ("form", pa.string()),
                            ("filed", pa.string()), ("accepted", pa.string()), ("report_date", pa.string()),
                            ("primary_doc", pa.string()), ("doc_desc", pa.string()), ("size", pa.int64())])
ISSUER_SCHEMA = pa.schema([("cik", pa.string()), ("name", pa.string()), ("tickers", pa.string()),
                           ("exchanges", pa.string()), ("country", pa.string()), ("country_code", pa.string()),
                           ("incorporated", pa.string()), ("category", pa.string()), ("foreign_location", pa.bool_())])
COUNTRY_ALIASES = {"INDIA": "IND", "CANADA (FEDERAL LEVEL)": "CAN", "KOREA, REPUBLIC OF": "KOR", "KOREA (SOUTH)": "KOR", "SOUTH KOREA": "KOR", "TAIWAN, PROVINCE OF CHINA": "TWN",
                   "TAIWAN": "TWN", "HONG KONG": "HKG", "CHINA": "CHN", "UNITED KINGDOM": "GBR", "RUSSIAN FEDERATION": "RUS",
                   "RUSSIA": "RUS", "VIET NAM": "VNM", "VIETNAM": "VNM", "TURKEY": "TUR", "TURKIYE": "TUR",
                   "IRAN, ISLAMIC REPUBLIC OF": "IRN", "UNITED ARAB EMIRATES": "ARE", "NETHERLANDS": "NLD",
                   "CZECH REPUBLIC": "CZE", "CZECHIA": "CZE"}


def _foreign_part(job: tuple) -> tuple[int, int]:
    path, names, out_f, out_i = job
    cols = {f.name: [] for f in FOREIGN_SCHEMA}
    prof = {f.name: [] for f in ISSUER_SCHEMA}
    with zipfile.ZipFile(path) as z:
        for name in names:
            j = json.loads(z.read(name))
            main = "-submissions-" not in name
            block = j.get("filings", {}).get("recent", {}) if main else j
            forms = block.get("form") or []
            hits = [i for i, f in enumerate(forms) if f in FOREIGN_FORMS]
            cik = name[3:13]
            for i in hits:
                cols["cik"].append(cik)
                for k, src in (("accession", "accessionNumber"), ("form", "form"), ("filed", "filingDate"),
                               ("accepted", "acceptanceDateTime"), ("report_date", "reportDate"),
                               ("primary_doc", "primaryDocument"), ("doc_desc", "primaryDocDescription"), ("size", "size")):
                    v = block.get(src) or []
                    cols[k].append(v[i] if i < len(v) else None)
            if main:
                b = (j.get("addresses") or {}).get("business") or {}
                if hits or b.get("isForeignLocation") == 1:
                    prof["cik"].append(cik)
                    prof["name"].append(j.get("name"))
                    prof["tickers"].append(",".join(j.get("tickers") or []))
                    prof["exchanges"].append(",".join(x or "" for x in (j.get("exchanges") or [])))
                    prof["country"].append(b.get("country") or b.get("stateOrCountryDescription"))
                    prof["country_code"].append(b.get("countryCode") or b.get("stateOrCountry"))
                    prof["incorporated"].append(j.get("stateOfIncorporationDescription") or j.get("stateOfIncorporation"))
                    prof["category"].append(j.get("category"))
                    prof["foreign_location"].append(b.get("isForeignLocation") == 1)
    cols["size"] = [int(x) if x is not None else None for x in cols["size"]]
    pq.write_table(pa.Table.from_pydict(cols, schema=FOREIGN_SCHEMA), out_f)
    pq.write_table(pa.Table.from_pydict(prof, schema=ISSUER_SCHEMA), out_i)
    return len(cols["cik"]), len(prof["cik"])


def _iso3(country: str | None, names: dict[str, str]) -> str | None:
    if not isinstance(country, str) or not country.strip():
        return None
    c = country.strip().upper()
    if c.endswith(", CANADA"):  # Canadian filers carry their province
        return "CAN"
    return COUNTRY_ALIASES.get(c) or names.get(c)


def write_foreign(root: Path, workers: int = 3, chunks: int = 48, log=print) -> pd.DataFrame:
    """sec_foreign_filings.parquet (every 20-F, 40-F and 6-K) and sec_foreign_issuers.parquet (filer, country by business
    address, counts). `earnings` flags 6-Ks whose own description says results of operations / earnings / results."""
    from concurrent.futures import ProcessPoolExecutor
    from country_data.core.catalogue import load_countries
    path = raw_dir(root) / "submissions.zip"
    names = _json_names(path)
    out = out_dir(root)
    parts = out / "sec_foreign_parts"
    parts.mkdir(parents=True, exist_ok=True)
    jobs = [(str(path), names[i::chunks], str(parts / f"f-{i:03d}.parquet"), str(parts / f"i-{i:03d}.parquet"))
            for i in range(chunks)]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        list(ex.map(_foreign_part, jobs))
    f = pd.concat([pd.read_parquet(j[2]) for j in jobs], ignore_index=True).drop_duplicates("accession")
    iss = pd.concat([pd.read_parquet(j[3]) for j in jobs], ignore_index=True).drop_duplicates("cik")
    for j in jobs:
        Path(j[2]).unlink()
        Path(j[3]).unlink()
    parts.rmdir()
    d = f["doc_desc"].fillna("").str.upper()
    f["earnings"] = f["form"].str.startswith("6-K") & d.str.contains(
        r"RESULTS OF OPERATION|EARNINGS|FINANCIAL RESULTS|QUARTERLY RESULTS|RESULTS FOR|INTERIM REPORT|HALF[- ]YEAR")
    f["transcript"] = d.str.contains("TRANSCRIPT")
    names_map = {c.name.upper(): c.iso3 for c in load_countries()}
    iss["country_iso3"] = [_iso3(c, names_map) for c in iss["country"]]
    g = f.groupby("cik")
    iss = iss.merge(pd.DataFrame({"n_annual": g["form"].apply(lambda s: s.str.match(r"(20|40)-F").sum()),
                                  "n_6k": g["form"].apply(lambda s: s.str.startswith("6-K").sum()),
                                  "n_earnings": g["earnings"].sum(), "first_filed": g["filed"].min(),
                                  "last_filed": g["filed"].max()}).reset_index(), on="cik", how="left")
    f.to_parquet(out / "sec_foreign_filings.parquet", index=False)
    iss.to_parquet(out / "sec_foreign_issuers.parquet", index=False)
    filers = iss[iss["n_annual"].fillna(0) + iss["n_6k"].fillna(0) > 0]
    log(f"SEC foreign issuers: {len(f):,} filings (20-F/40-F {int(f['form'].str.match(r'(20|40)-F').sum()):,}, "
        f"6-K {int(f['form'].str.startswith('6-K').sum()):,}, flagged earnings {int(f['earnings'].sum()):,}, "
        f"transcripts {int(f['transcript'].sum()):,}) from {len(filers):,} filers in "
        f"{filers['country'].nunique()} countries; {f['filed'].min()} to {f['filed'].max()}")
    home_links(root, log)
    return iss


def home_links(root: Path, log=print) -> pd.DataFrame:
    """sec_home_links.parquet: the share at home of each foreign company with annual reports at the SEC (cik, name, iso3 of
    its business address, symbol, match), so that Toyota's 20-F figures also serve 7203.T. Names are matched as European
    filers' are (filings/esef.py), but never by a close name: a company's US line usually carries the same Yahoo name as
    its share at home, and among small Chinese companies nine close names in ten are another company's."""
    from country_data.filings import esef
    out, eq = out_dir(root), equity_dir(root)
    iss = pd.read_parquet(out / "sec_foreign_issuers.parquet", columns=["cik", "name", "tickers", "country_iso3", "n_annual"])
    iss = iss[iss["n_annual"].fillna(0) > 0]
    f = pd.read_parquet(out / "sec_foreign_filings.parquet", columns=["cik", "form", "filed"])
    span = f[f["form"].str.match(r"(20|40)-F")].groupby("cik")["filed"].agg(first="min", last="max").astype(str)
    money = pd.read_parquet(out / "sec_annual.parquet", columns=["cik", "metric", "end", "unit"])
    if (out / "sec_fsds_annual.parquet").exists():  # reports since spring 2026 are only there
        face = pd.read_parquet(out / "sec_fsds_annual.parquet", columns=["cik", "metric", "end", "uom"])
        money = pd.concat([money, face.rename(columns={"uom": "unit"})])
    money = money[money["metric"] == "total_assets"].groupby("cik")["unit"].unique()  # some add a dollar translation
    co = pd.read_parquet(eq / "company.parquet", columns=["symbol", "iso3", "name", "market_cap", "currency"])
    co = co.drop_duplicates("symbol").set_index("symbol")
    usd = pd.read_parquet(eq / "classification.parquet", columns=["symbol", "market_cap_usd"]).drop_duplicates("symbol")
    rate = (usd.set_index("symbol")["market_cap_usd"].reindex(co.index) / co["market_cap"]).groupby(co["currency"]).median()
    value = co["market_cap"] * co["currency"].map(rate)  # in dollars (the classification lacks the newest markets)
    us = co.loc[co["iso3"] == "USA", "name"].dropna()
    filers = iss.rename(columns={"cik": "lei", "country_iso3": "iso3"}).merge(span, left_on="lei", right_index=True)
    filers["filed_in"], filers["currencies"] = filers["iso3"], [list(money.get(c, [])) for c in filers["lei"]]
    filers["names"] = [[*dict.fromkeys([*(us[t] for t in (tickers or "").replace(".", "-").split(",") if t in us.index),
                                        re.sub(r"\s*[/\\]\s*([A-Z]{2,}\s*[/\\]?)?$", "", name)])]  # "TOYOTA MOTOR CORP/"
                       for tickers, name in zip(filers["tickers"], filers["name"])]
    lk = esef.link(filers, esef.listings(root)).rename(columns={"lei": "cik"})
    lk.loc[lk["match"].str.startswith("close"), ["symbol", "match"]] = [None, "no match"]
    traded = pd.read_parquet(eq / "company_stats.parquet", columns=["symbol", "traded_value_3m_usd"]).drop_duplicates("symbol")

    def to_us_line(per_symbol: pd.Series) -> pd.Series:  # the linked share's number over the US line's
        at_us = filers.set_index("lei")["tickers"].fillna("").str.replace(".", "-").str.split(",").map(
            lambda ts: per_symbol.reindex([t for t in ts if t in us.index]).max())
        return lk["symbol"].map(per_symbol) / lk["cik"].map(at_us)

    # a share in another country must carry the US line's company value (Orion S.A. is not Orion Oyj of Helsinki); one in
    # Germany, where thousands of foreign shares are quoted, also a hundredth of its trading (Qiagen's does, NXP's does not)
    size, trading = to_us_line(value), to_us_line(traded.set_index("symbol")["traded_value_3m_usd"])
    copy = lk["symbol"].str.endswith(".DE").fillna(False).astype(bool) & (trading < 0.01)
    lk.loc[lk["match"].str.contains("another country") & ((size > 3) | (size < 1 / 3) | copy),
           ["symbol", "match"]] = [None, "namesake or thin copy in another country"]
    t = iss.rename(columns={"country_iso3": "iso3"})[["cik", "name", "iso3"]].merge(lk, on="cik")
    t.to_parquet(out / "sec_home_links.parquet", index=False)
    log(f"SEC foreign filers: {int(t['symbol'].notna().sum()):,} of {len(t):,} with annual reports linked to a share at home")
    return t
