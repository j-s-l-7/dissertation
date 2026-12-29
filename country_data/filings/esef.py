"""European and UK annual figures from ESEF reports (filings.xbrl.org xBRL-JSON), FY2020 onward.

  python -m country_data bulk esef      # index + xBRL-JSON per filing (data/raw/esef)
  python -m country_data esef           # read the new reports, link to the price universe, write

From each report, the headline IFRS facts (no breakdown dimensions) for the report's own fiscal year: revenue,
net income (attributable to owners, else total), equity (attributable to owners, else total), total assets,
liabilities, cash, operating cash flow and basic EPS, as reported (currency kept). `known_from` is the date the
report entered the repository (filings.xbrl.org `date_added`): a proxy for publication, later than the issuer's
own release. Companies are identified by LEI; GLEIF's free API gives the home country, the legal name, other names and
their Latin spelling, which are matched to the Yahoo universe in the home country, then in the country of the report:
the same name in plain letters without its legal form ("Volvo" for Aktiebolaget Volvo and AB Volvo (publ)), then also
without "group" or "holding". A company listed in neither is linked to the same name in another country, if it reports
in the same currency (Airbus, registered in the Netherlands, is listed in Paris); the last resort is a close name. A
company with several share lines is linked to the most traded one, abroad when it mostly trades there (Jardine Matheson
in Singapore); a stock has one filer at a time. Filers no rule can place (renamed, or filed under a longer legal name, as
Air Liquide) stand in config/filer_links.toml, each checked by eye.
Only reports newer than the stored table are read (`--full` reads all of them again, about 57 GB).
Coverage caveats: ESEF starts with financial years 2020/2021; filings.xbrl.org is incomplete and, in Dec 2026,
holds no German or Irish filings; ESMA reviews found tagging problems (signs, scale), so values are checked
against each other (assets = liabilities + equity) and flagged, not edited.
"""
from __future__ import annotations

import json
import os
import re
import time
import tomllib
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher, get_close_matches
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from country_data.core import paths
from country_data.core.universe import economies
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
# legal forms, in plain letters (names are folded first, so "Spółka Akcyjna" is "spolka akcyjna")
FORMS = re.compile(
    r"\b(?:aktiebolaget|aktiebolag|aktiengesellschaft|aktieselskabet|aktieselskab|allmennaksjeselskap|osakeyhtio|julkinen|"
    r"societe anonyme(?: a (?:conseil d administration|directoire(?: et conseil de surveillance)?))?|societe europeenne|"
    r"societas europaea|societe en commandite(?: par actions)?|societe|societa(?: cooperativa)? per azioni|"
    r"societa cooperativa|societa|per azioni|sociedade? anonima|sociedade aberta|sgps|naamlo(?:ze|oze) vennootschap|"
    r"besloten vennootschap|kommanditgesellschaft auf aktien|kgaa|spolka akcyjna|spolka europejska|"
    r"w (?:upadlosci|restrukturyzacji|likwidacji)|public limited (?:liability )?company|nyrt|zrt|"
    r"nyilvanosan mukodo reszvenytarsasag|anonym[oi]s? etair[e]?ia|s g p s|s a i c|a b e e|s p a|s c a|p l c|s a|s e|n v|"
    r"b v|a s a|a s|d d|a d|a e|a g|plc|sa|se|nv|bv|ab|abp|as|asa|oyj|spa|ag|sca|publ|ltd|limited|corporation|corp|company|co|"
    r"inc|the)\b|^s c (?=\w)|(?<=\w) (?:ord|sas|s a s|comm va)$")  # Yahoo: "S.C. Romcarbon", "3i Group Ord", "Montea Comm. VA"
GROUP = re.compile(r"\b(?:groupe|group|gruppo|gruppen|gruppe|grupo|grupa(?: kapitalowa)?|konsernet|koncernen?|"
                   r"holdings?|holdingi)\b")
# registers write the short name after the long one: "TELECOM ITALIA SPA O TIM S.P.A.", "... IN FORMA ABBREVIATA ..."
SHORT = re.compile(r"\b(?:o in forma abbreviata|in forma abbreviata|in breve|ovvero|siglabile(?: in)?|abbreviabile in|"
                   r"con la sigla|con sigla|con la dicitura|o anche|in sigla|abbreviated(?: as)?)\b|\s+o\s+")
LETTERS = str.maketrans({"ø": "o", "æ": "ae", "ß": "ss", "ł": "l", "đ": "d", "þ": "th", "ð": "d", "œ": "oe", "ı": "i"})


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "esef"


def _squeeze(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def fold(name) -> str:
    """A name in plain lower-case letters and digits, one space between words."""
    s = unicodedata.normalize("NFKD", (name if isinstance(name, str) else "").lower().translate(LETTERS))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return _squeeze(re.sub(r"[^a-z0-9]+", " ", re.sub(r"[’`´']", " ", s).replace("&", " and ")))


def name_keys(name) -> tuple[list[str], list[str]]:
    """What a company name is matched on: the name and its stated short forms without the legal form, then the same also
    without words like group and holding (tried second, so Heineken is not taken for Heineken Holding). Of a name
    partly in another alphabet at least four letters must be left: SK Telecom's Korean name leaves "SK", its parent."""
    whole, plain = fold(name), []
    mixed = isinstance(name, str) and any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in name)
    for part in [whole] + [p for p in SHORT.split(whole) if p and p.strip() != whole]:
        key = _squeeze(FORMS.sub(" ", part)) or _squeeze(part)
        if len(key) >= (4 if mixed else 2):
            plain.append(key)
    looser = [k for k in (_squeeze(GROUP.sub(" ", p)) for p in plain) if len(k) >= 3]
    return list(dict.fromkeys(plain)), list(dict.fromkeys(looser))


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


def gleif(leis: list[str], saved: Path, log=print) -> dict[str, list]:
    """What GLEIF's free API holds on a company: every name, the legal name first, then its other names and their Latin
    spelling (Greek and Hebrew companies are found by these); the country of its legal address; and the day it was asked.
    Answers are kept in `saved` and asked for again after 90 days, 100 companies a call."""
    out = json.loads(saved.read_text()) if saved.exists() else {}
    old = (date.today() - timedelta(days=90)).isoformat()
    leis = [lei for lei in leis if lei not in out or out[lei][2] < old]
    for i in range(0, len(leis), 100):
        for attempt in range(3):
            try:
                r = requests.get("https://api.gleif.org/api/v1/lei-records", timeout=120,
                                 params={"filter[lei]": ",".join(leis[i:i + 100]), "page[size]": 100},
                                 headers={"Accept": "application/vnd.api+json"})
                r.raise_for_status()
                for rec in r.json().get("data", []):
                    e = rec["attributes"]["entity"]
                    names = [(e.get("legalName") or {}).get("name")]
                    names += [o.get("name") for k in ("otherNames", "transliteratedOtherNames") for o in e.get(k) or []]
                    out[rec["id"]] = [[n for n in dict.fromkeys(names) if n], (e.get("legalAddress") or {}).get("country"),
                                      date.today().isoformat()]
                tmp = saved.with_suffix(".tmp")
                tmp.write_text(json.dumps(out, ensure_ascii=False))
                tmp.replace(saved)
                break
            except Exception as e:  # noqa: BLE001
                log(f"  GLEIF names {i}: {type(e).__name__} (attempt {attempt + 1})")
                time.sleep(5 * (attempt + 1))
        time.sleep(0.5)
    return out


def listings(root: Path) -> pd.DataFrame:
    """The shares a filer can be linked to, most traded first: every listing outside the USA but the depositary receipts and
    foreign boards of Brazil, Mexico and London. `anywhere`: may also be the share of a company from another country, if it
    trades and is not on Vienna's, Bangkok's or the Andean boards of foreign shares."""
    from country_data.equity.classify import explicit_secondary
    eq, cols = equity_dir(root), ["symbol", "iso3", "name", "market_cap", "financial_currency"]
    tables = [eq / f"{t}.parquet" for t in ("company", "india_companies", "eod_companies")]
    u = pd.concat([pd.read_parquet(t).reindex(columns=cols) for t in tables if t.exists()], ignore_index=True)
    traded = pd.read_parquet(eq / "company_stats.parquet", columns=["symbol", "traded_value_3m_usd"])
    u = u[u["iso3"] != "USA"].drop_duplicates("symbol").merge(traded.drop_duplicates("symbol"), on="symbol", how="left")
    u = u[[explicit_secondary(r) is None for r in u[["symbol", "iso3", "name"]].to_dict("records")]]
    u["anywhere"] = ~u["iso3"].isin(["AUT", "THA", "CHL", "COL", "PER"]) & u["traded_value_3m_usd"].gt(0)
    return u.sort_values(["traded_value_3m_usd", "market_cap"], ascending=False, na_position="last")


WAYS = ("exact name", "same name without group or holding")  # how a name is found in a country, best first
ELSEWHERE, CLOSE = 20, 30  # ranks after the home country (0, 1) and the country of the report (10, 11)
BUSIER = 3  # a line abroad with the same name and reporting currency that trades this many times more is the main one


def link(filers: pd.DataFrame, universe: pd.DataFrame, by_hand: dict | None = None) -> pd.DataFrame:
    """filers: lei, iso3 (home), filed_in (iso3), names (list, legal name first), currencies of the reports (list), first
    and last period end. universe: see `listings`. by_hand: {lei: symbol}, used before any rule. One row per filer: lei,
    symbol, match (how it was found, or why not)."""
    index: tuple[dict, dict] = ({}, {})
    anywhere, by_country, key = {}, {}, {}
    traded = universe.set_index("symbol")["traded_value_3m_usd"].fillna(0).to_dict()
    for r in universe.itertuples():
        keys = name_keys(r.name)
        for way in range(len(WAYS)):
            for k in keys[way][:1]:
                index[way].setdefault((r.iso3, k), r.symbol)
        for k in keys[0][:1]:
            key[r.symbol] = k
            if r.anywhere and len(k) >= 3 and isinstance(r.financial_currency, str):
                anywhere.setdefault((r.financial_currency, k), r.symbol)
    for iso3, k in index[0]:
        if len(k) >= 8:  # short names are too easily "close" to another company's
            by_country.setdefault(iso3, []).append(k)
    rows = []
    for r in filers.itertuples():
        if (by_hand or {}).get(r.lei) in traded:
            rows.append((r.lei, -1, 0, by_hand[r.lei], "checked by eye", r.first, r.last))
            continue
        keys, places = [name_keys(n) for n in r.names], list(dict.fromkeys([r.iso3, r.filed_in]))
        found = [(10 * p + way, n, index[way][(place, k)], WAYS[way]) for p, place in enumerate(places)
                 for way in range(len(WAYS)) for n, ks in enumerate(keys) for k in ks[way] if (place, k) in index[way]]
        found = found or [(ELSEWHERE, n, anywhere[(c, k)], "exact name, listed in another country")
                          for n, ks in enumerate(keys) for k in ks[0] for c in r.currencies if (c, k) in anywhere]
        if not found:
            found = [(CLOSE, 0, index[0][(place, c)], f"close name {SequenceMatcher(None, c, k).ratio():.2f}")
                     for ks in keys[:1] for k in ks[0][:1] if len(k) >= 8 for place in places
                     for c in get_close_matches(k, by_country.get(place, []), n=1, cutoff=0.9)]
        rank, n, symbol, how = min(found, key=lambda f: f[:2]) if found else (99, 0, None, "no match")
        for busy in {anywhere.get((c, key.get(symbol))) for c in r.currencies} - {None}:
            if traded[busy] > BUSIER * traded[symbol]:  # Jardine Matheson trades in Singapore, hardly in London
                symbol, how = busy, f"{how}, mostly traded in another country"
        rows.append((r.lei, rank, n, symbol, f"{how} (another name of the company)" if n else how, r.first, r.last))
    t = pd.DataFrame(rows, columns=["lei", "rank", "n", "symbol", "match", "first", "last"])
    # a stock has one filer at a time: the best match keeps it, another keeps it only for years the best does not cover
    # (never one from another country: Eurobank Limited of Cyprus is not Eurobank S.A. of Athens)
    order = t[t["symbol"].notna()].sort_values(["rank", "n", "last"], ascending=[True, True, False])
    for symbol, g in order.groupby("symbol", sort=False):
        kept: list = []
        for r in g.itertuples():
            if not kept or r.rank != ELSEWHERE and all(r.last < k.first or r.first > k.last for k in kept):
                kept.append(r)
                if len(kept) > 1:
                    t.loc[r.Index, "match"] = f"{r.match}, other years than the main filer"
            else:
                t.loc[r.Index, ["symbol", "match"]] = [None, f"stock of another filer ({symbol})"]
    return t[["lei", "symbol", "match"]]


FACTS = ["metric", "value", "unit", "concept", "lei", "filing_id", "country", "period_end", "known_from"]


def read_reports(root: Path, full: bool = False, log=print) -> pd.DataFrame:
    """The headline facts of every stored report. Reports older than the stored table are taken from it."""
    d, table = raw_dir(root), equity_dir(root) / "exchange" / "EUR" / "esef_annual.parquet"
    old, since = pd.DataFrame(columns=FACTS), 0.0
    if table.exists() and not full:
        old, since = pd.read_parquet(table, columns=FACTS), table.stat().st_mtime
    rows, n = [], 0
    for r in pd.read_parquet(d / "index.parquet").itertuples():
        path = d / "json" / str(r.country) / f"{r.id}.json"
        if not r.period_end or not path.exists() or path.stat().st_mtime <= since:
            continue
        n += 1
        try:
            facts = parse_file(path, str(r.period_end)[:10])
        except (json.JSONDecodeError, ValueError) as e:
            log(f"  {path.name}: {type(e).__name__}")
            continue
        rows += [{**f, "filing_id": r.id, "country": r.country, "period_end": str(r.period_end)[:10],
                  "known_from": str(r.date_added)[:10]} for f in facts]
    log(f"ESEF: {n:,} new reports read, {len(rows):,} facts; {len(old):,} facts already stored")
    new = pd.DataFrame(rows, columns=FACTS)
    return new if old.empty else old if new.empty else pd.concat([old, new], ignore_index=True)


def run(root: Path, full: bool = False, log=print) -> dict:
    started = time.time()
    df = read_reports(root, full, log)
    if df.empty:
        log("ESEF: no parsed facts yet")
        return {"facts": 0}
    # a company and year filed twice (a correction): keep the first filing
    df = df.sort_values("known_from", kind="stable").drop_duplicates(["lei", "period_end", "metric"], keep="first")
    wide = df.pivot_table(index=["lei", "period_end"], columns="metric", values="value", aggfunc="first")
    check = (wide.get("total_assets") - wide.get("liabilities") - wide.get("equity")).abs() / wide.get("total_assets")
    df = df.merge(check.rename("identity_gap").reset_index(), on=["lei", "period_end"], how="left")
    df["flag"] = (df["identity_gap"] > 0.02).map({True: "assets != liabilities + equity (check sign/scale)", False: ""})
    out = equity_dir(root) / "exchange" / "EUR"
    out.mkdir(parents=True, exist_ok=True)
    known = gleif(sorted(df["lei"].dropna().unique()), raw_dir(root) / "gleif_names.json", log)
    to_iso3 = {e["iso2"]: e["iso3"] for e in economies()}
    names, home = {lei: v[0] for lei, v in known.items()}, {lei: to_iso3.get(v[1]) for lei, v in known.items()}
    if (out / "esef_entities.parquet").exists():  # a company GLEIF has not answered for yet: the name stored before
        before = pd.read_parquet(out / "esef_entities.parquet", columns=["lei", "legal_name"]).dropna()
        names = {**{lei: [n] for lei, n in zip(before["lei"], before["legal_name"])}, **names}
    nm = df[["lei", "country"]].drop_duplicates("lei")
    nm["filed_in"] = nm["country"].map(ISO2_TO_3)
    nm["iso3"] = nm["lei"].map(home).fillna(nm["filed_in"])
    nm["names"] = nm["lei"].map(names)
    nm["legal_name"] = nm["names"].map(lambda n: n[0] if isinstance(n, list) and n else None)
    span = df.groupby("lei")["period_end"].agg(first="min", last="max")
    money = df[df["metric"] == "total_assets"].groupby("lei")["unit"].unique()
    nm = nm.merge(span, left_on="lei", right_index=True)
    nm["currencies"] = [list(money.get(lei, [])) for lei in nm["lei"]]
    checked = paths.CONFIG / "filer_links.toml"
    by_hand = tomllib.loads(checked.read_text()).get("links", {}) if checked.exists() else {}
    lk = link(nm.dropna(subset=["legal_name"]), listings(root), by_hand)
    nm = nm.drop(columns=["names", "filed_in", "first", "last", "currencies"]).merge(lk, on="lei", how="left")
    df = df.merge(nm[["lei", "legal_name", "symbol", "match"]], on="lei", how="left")
    for t, name in ((nm, "esef_entities.parquet"), (df, "esef_annual.parquet")):
        tmp = out / f"{name}.tmp"
        t.to_parquet(tmp, index=False)
        tmp.replace(out / name)
    os.utime(out / "esef_annual.parquet", (started, started))  # a report stored during this run is read next time
    linked = nm["symbol"].notna().sum()
    ways = nm["match"].str.replace(r" [0-9.]+$| \([A-Z0-9.-]+\)$", "", regex=True).value_counts().to_dict()
    log(f"ESEF: {len(df):,} facts, {df['lei'].nunique():,} companies, {df['period_end'].nunique()} period ends; "
        f"{linked:,} linked to a Yahoo symbol ({ways})")
    return {"facts": len(df), "companies": int(df["lei"].nunique()), "linked": int(linked)}
