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
import tomllib
import zipfile
from pathlib import Path

import pandas as pd
import requests

from .equity import equity_dir

CONFIG = Path(__file__).resolve().parent.parent / "config" / "local.toml"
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


def user_agent() -> str:
    contact = tomllib.loads(CONFIG.read_text()).get("sec_contact") if CONFIG.exists() else None
    if not contact:
        raise RuntimeError("SEC needs a contact: put sec_contact = \"...\" in config/local.toml")
    return f"dissertation-research {contact}"


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "sec"


def out_dir(root: Path) -> Path:
    return equity_dir(root) / "exchange" / "USA"


def download(root: Path, name: str, log=print) -> Path:
    path = raw_dir(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(BULK[name], headers={"User-Agent": user_agent()}, stream=True, timeout=600) as r:
        r.raise_for_status()
        tmp = path.with_suffix(".part")
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(chunk_size=1 << 22):
                fh.write(chunk)
        tmp.replace(path)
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


def parse_facts(path: Path) -> pd.DataFrame:
    """Curated XBRL facts for every filer: cik, taxonomy, concept, unit, start, end, val, fy, fp, form, filed."""
    rows = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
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
                            rows.append((cik, tax, concept, unit, v.get("start"), v.get("end"), v.get("val"),
                                         v.get("fy"), v.get("fp"), v.get("form"), v.get("filed"), v.get("frame")))
    return pd.DataFrame(rows, columns=["cik", "taxonomy", "concept", "unit", "start", "end", "val", "fy", "fp",
                                       "form", "filed", "frame"])


def run(root: Path, log=print) -> dict:
    out = out_dir(root)
    out.mkdir(parents=True, exist_ok=True)
    sub = download(root, "submissions.zip", log)
    companies, events = parse_submissions(sub)
    companies.to_parquet(out / "sec_companies.parquet", index=False)
    events.to_parquet(out / "sec_events.parquet", index=False)
    log(f"SEC: {len(companies):,} filers, {len(events):,} delisting/deregistration filings")
    facts_zip = download(root, "companyfacts.zip", log)
    facts = parse_facts(facts_zip)
    facts.to_parquet(out / "sec_facts.parquet", index=False)
    log(f"SEC: {len(facts):,} financial facts from {facts['cik'].nunique():,} filers")
    return {"companies": len(companies), "events": len(events), "facts": len(facts)}
