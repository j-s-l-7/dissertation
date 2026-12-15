"""European and UK annual figures from ESEF reports (filings.xbrl.org xBRL-JSON), FY2020 onward.

  python -m country_data bulk esef      # index + xBRL-JSON per filing (data/raw/esef)
  python -m country_data esef           # parse, link to the price universe, write

From each report, the headline IFRS facts (no breakdown dimensions) for the report's own fiscal year: revenue,
net income (attributable to owners, else total), equity (attributable to owners, else total), total assets,
liabilities, cash, operating cash flow and basic EPS, as reported (currency kept). `known_from` is the date the
report entered the repository (filings.xbrl.org `date_added`): a proxy for publication, later than the issuer's
own release. Companies are identified by LEI; GLEIF's free API gives the legal name, which is matched to the
Yahoo universe within the same country (exact normalised name, else a close match), and every match is logged.
Coverage caveats: ESEF starts with financial years 2020/2021; filings.xbrl.org is incomplete and, in Dec 2026,
holds no German or Irish filings; ESMA reviews found tagging problems (signs, scale), so values are checked
against each other (assets = liabilities + equity) and flagged, not edited.
"""
from __future__ import annotations

import json
import re
import time
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd
import requests

from country_data.equity.prices import equity_dir

CONCEPTS = {  # metric -> ifrs-full concepts in order of preference
    "revenue": ["Revenue", "RevenueFromContractsWithCustomers"],
    "net_income": ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "equity": ["EquityAttributableToOwnersOfParent", "Equity"],
    "total_assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "cash": ["CashAndCashEquivalents"],
    "operating_cash_flow": ["CashFlowsFromUsedInOperatingActivities"],
    "eps_basic": ["BasicEarningsPerShare"],
}
DURATION = {"revenue", "net_income", "operating_cash_flow", "eps_basic"}
# the countries taken from filings.xbrl.org, in download order (POL, GRC, ROU and LUX have a price universe or SEC
# filers, so they come before the rest). Ukraine is left out: no price universe, and a third of the index.
ISO2_TO_3 = {"GB": "GBR", "FR": "FRA", "NL": "NLD", "IT": "ITA", "SE": "SWE", "DE": "DEU", "IE": "IRL", "CH": "CHE",
             "FI": "FIN", "DK": "DNK", "NO": "NOR", "ES": "ESP", "BE": "BEL", "AT": "AUT", "PT": "PRT",
             "PL": "POL", "GR": "GRC", "RO": "ROU", "LU": "LUX",
             "HR": "HRV", "MT": "MLT", "HU": "HUN", "LT": "LTU", "SI": "SVN", "IS": "ISL", "SK": "SVK", "EE": "EST",
             "LV": "LVA", "CY": "CYP", "CZ": "CZE"}
LEGAL = re.compile(r"\b(plc|p\.l\.c\.|s\.?a\.?|s\.?e\.?|n\.?v\.?|ab|\(publ\)|publ|s\.?p\.?a\.?|ltd|limited|group|holdings?|"
                   r"ag|asa|a/s|oyj|corporation|corp|company|co|inc|the|sca|se\b|spa|nv|bv)\b\.?", re.I)


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "esef"


def norm(name: str) -> str:
    s = (name or "").lower().replace("&", " and ")
    s = LEGAL.sub(" ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_file(path: Path, period_end: str) -> list[dict]:
    j = json.loads(path.read_text())
    want = {f"ifrs-full:{c}": (m, i) for m, cs in CONCEPTS.items() for i, c in enumerate(cs)}
    best: dict = {}
    lei = None
    for f in (j.get("facts") or {}).values():
        dims = f.get("dimensions", {})
        concept = dims.get("concept")
        if concept not in want or set(dims) - {"concept", "entity", "period", "unit", "language"}:
            continue
        metric, rank = want[concept]
        period = dims.get("period", "")
        if metric in DURATION:
            if "/" not in period:
                continue
            start, end = period.split("/")
            days = (pd.Timestamp(end) - pd.Timestamp(start)).days
            if not 350 <= days <= 380:
                continue
        else:
            if "/" in period:
                continue
            end = period
        # instants and period ends are written as the next day's midnight in xBRL-JSON
        end_date = (pd.Timestamp(end) - pd.Timedelta(days=1)).date().isoformat() if "T00:00:00" in end else end[:10]
        if end_date != period_end:
            continue
        try:
            value = float(f.get("value"))
        except (TypeError, ValueError):
            continue
        lei = lei or dims.get("entity", "").split(":")[-1]
        if metric not in best or rank < best[metric]["rank"]:
            best[metric] = {"metric": metric, "value": value, "unit": dims.get("unit", "").split(":")[-1],
                            "concept": concept, "rank": rank}
    return [{**v, "lei": lei} for v in best.values()]


def gleif_names(leis: list[str], log=print) -> dict[str, str]:
    """Legal names from GLEIF's free API, up to 100 LEIs a call."""
    out = {}
    for i in range(0, len(leis), 100):
        chunk = leis[i:i + 100]
        try:
            r = requests.get("https://api.gleif.org/api/v1/lei-records", timeout=120,
                             params={"filter[lei]": ",".join(chunk), "page[size]": 100},
                             headers={"Accept": "application/vnd.api+json"})
            for rec in r.json().get("data", []):
                out[rec["id"]] = rec["attributes"]["entity"]["legalName"]["name"]
        except Exception as e:  # noqa: BLE001
            log(f"  GLEIF names {i}: {type(e).__name__}")
        time.sleep(0.5)
    return out


def link(names: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """names: lei, iso3, legal_name. universe: symbol, iso3, name (primary listings). Exact normalised match first,
    else the closest name in the same country if its similarity is at least 0.9."""
    rows = []
    by_c = {c: g for c, g in universe.assign(n=universe["name"].map(norm)).groupby("iso3")}
    for r in names.itertuples():
        g = by_c.get(r.iso3)
        n = norm(r.legal_name)
        if g is None or not n:
            rows.append({"lei": r.lei, "symbol": None, "match": "no candidates"})
            continue
        exact = g[g["n"] == n]
        if len(exact):
            rows.append({"lei": r.lei, "symbol": exact["symbol"].iat[0], "match": "exact name"})
            continue
        scores = g["n"].map(lambda x: SequenceMatcher(None, n, x).ratio())
        i = scores.idxmax()
        rows.append({"lei": r.lei, "symbol": g.at[i, "symbol"] if scores[i] >= 0.9 else None,
                     "match": f"close name {scores[i]:.2f}" if scores[i] >= 0.9 else "no match"})
    return pd.DataFrame(rows)


def run(root: Path, log=print) -> dict:
    d = raw_dir(root)
    idx = pd.read_parquet(d / "index.parquet")
    rows = []
    for r in idx.itertuples():
        path = d / "json" / str(r.country) / f"{r.id}.json"
        if not path.exists() or not r.period_end:
            continue
        try:
            facts = parse_file(path, str(r.period_end)[:10])
        except (json.JSONDecodeError, ValueError) as e:
            log(f"  {path.name}: {type(e).__name__}")
            continue
        for f in facts:
            rows.append({**f, "filing_id": r.id, "country": r.country, "period_end": str(r.period_end)[:10],
                         "known_from": str(r.date_added)[:10]})
    df = pd.DataFrame(rows)
    if df.empty:
        log("ESEF: no parsed facts yet")
        return {"facts": 0}
    # a company and year filed twice (a correction): keep the first filing
    df = df.sort_values("known_from").drop_duplicates(["lei", "period_end", "metric"], keep="first")
    wide = df.pivot_table(index=["lei", "period_end"], columns="metric", values="value", aggfunc="first")
    check = (wide.get("total_assets") - wide.get("liabilities") - wide.get("equity")).abs() / wide.get("total_assets")
    df = df.merge(check.rename("identity_gap").reset_index(), on=["lei", "period_end"], how="left")
    df["flag"] = (df["identity_gap"] > 0.02).map({True: "assets != liabilities + equity (check sign/scale)", False: ""})
    leis = sorted(df["lei"].dropna().unique())
    names = gleif_names(leis, log)
    nm = df[["lei", "country"]].drop_duplicates("lei").assign(iso3=lambda x: x["country"].map(ISO2_TO_3),
                                                              legal_name=lambda x: x["lei"].map(names))
    u = pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol", "iso3", "name"])
    cls = pd.read_parquet(equity_dir(root) / "classification.parquet", columns=["symbol", "listing_type"])
    # markets added to the universe after the last `equity classify` run have no listing type yet: treat their
    # listings as candidates (the match stays within the filer's own country, where an issuer's listing is primary)
    u = u.merge(cls, on="symbol", how="left")
    u = u[u["listing_type"].fillna("primary") == "primary"]
    lk = link(nm.dropna(subset=["iso3", "legal_name"]), u)
    nm = nm.merge(lk, on="lei", how="left")
    out = equity_dir(root) / "exchange" / "EUR"
    out.mkdir(parents=True, exist_ok=True)
    df = df.merge(nm[["lei", "legal_name", "symbol", "match"]], on="lei", how="left").drop(columns=["rank"])
    df.to_parquet(out / "esef_annual.parquet", index=False)
    nm.to_parquet(out / "esef_entities.parquet", index=False)
    linked = nm["symbol"].notna().sum()
    log(f"ESEF: {len(df):,} facts, {df['lei'].nunique():,} companies, {df['period_end'].nunique()} period ends; "
        f"{linked:,} linked to a Yahoo symbol ({nm['match'].value_counts().to_dict()})")
    return {"facts": len(df), "companies": int(df["lei"].nunique()), "linked": int(linked)}
