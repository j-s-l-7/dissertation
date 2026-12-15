"""Company classification: security type, listing type, sector, industry and size.

Rule-based and re-runnable offline: the rules read company.parquet and sectors.parquet and write
classification.parquet, so a universe rebuild never wipes them. Every row records the rule that decided its
listing type (`listing_rule`), so any call can be audited.

- security_type: common, preferred, unit, B share, depositary receipt, fund or trust, REIT, shell/SPAC.
- listing_type: primary, or secondary with primary_symbol (cross-listing of a company whose home is elsewhere).
  Listings are grouped by normalised company name across markets. The home market comes from the legal form
  (AG -> CHE/DEU, plc -> GBR/IRL, Inc. -> USA/CAN, S.A.B. de C.V. -> MEX, ...), then the reporting currency;
  Xetra loses ties because it quotes thousands of foreign companies. A name match only counts when the USD
  market caps are within 3x (a cross-listing carries its company's market cap; a namesake does not), and
  A+H pairs (Shanghai/Shenzhen + Hong Kong) stay two primary listings. US ADRs (NVS for Novartis) therefore come
  out secondary, and Swiss firms that report in USD (UBS, Novartis) stay primary.
- sector, industry: Yahoo's 11 sectors and about 145 industries (Morningstar scheme), from its screener.
- market_cap_usd and size: conventional buckets (mega >= 200bn, large >= 10bn, mid >= 2bn, small >= 300m,
  micro >= 50m, nano below), converted with the stored Yahoo FX close on or before the universe date.

The real fix for domicile is ISIN (country prefix) from each exchange's official list; that comes in phase B.
"""
from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd

from country_data.equity.prices import EXCHANGES, LOCAL_CCY, equity_dir

SIZE_BUCKETS = [(200e9, "Mega cap"), (10e9, "Large cap"), (2e9, "Mid cap"), (300e6, "Small cap"),
                (50e6, "Micro cap"), (0, "Nano cap")]

# Legal form -> possible home markets (checked in order; first match wins).
# Case-sensitive on purpose: ignoring case lets ordinary words ("se", "ag") read as legal forms.
FORM_HOME: list[tuple[re.Pattern, set[str]]] = [(re.compile(p), s) for p, s in [
    (r"\bS\.?\s?A\.?\s?B\.?\s?(de|DE)\s?C\.?\s?V\.?|\bS\.?\s?A\.?\s?(de|DE)\s?C\.?\s?V\.?|\bS\.?A\.?P\.?I\.?\b", {"MEX"}),
    (r"\bAG\b|\bKGaA\b|\bGmbH\b", {"DEU", "CHE"}),
    (r"\bN\.?\s?V\.?$|\bN\.V\.", {"NLD"}),
    (r"\bS\.?[pP]\.?A\.?(?!\w)", {"ITA"}),
    (r"\b(plc|PLC|Plc)\b|\bp\.l\.c\.", {"GBR", "IRL"}),
    (r"\bAB\b|\(publ\)", {"SWE"}),
    (r"\bTbk\b", {"IDN"}),
    (r"\bS\.?E\.?$|\bSE\b", {"DEU", "FRA", "NLD", "ITA", "IRL", "SWE"}),
    (r"\bInc\.?\b|\bIncorporated\b|\bCorporation\b|\bCorp\.?\b", {"USA", "CAN"}),
]]
# Non-US legal forms. A company with one of these that reports in USD (BHP Group Limited, Teva ... Limited,
# STMicroelectronics N.V.) is not a US company just because its ADR shares its reporting currency.
NON_US_FORM = re.compile(r"\b(Limited|Ltd|plc|PLC|Plc|N\.V|S\.A|AG|SE|AB|ASA|Oyj|A/S|Tbk|Bhd|Berhad|S\.p\.A|KGaA|GmbH)(?!\w)")
# Words dropped when matching names across markets.
NAME_NOISE = re.compile(
    r"\b(inc|incorporated|corp|corporation|co|company|companies|ltd|limited|plc|ag|se|sa|s a|spa|s p a|nv|n v|bv|"
    r"ab|publ|asa|oyj|as|a s|kgaa|gmbh|sab|de|cv|c v|sapi|holding|holdings|group|the|tbk|pt|bhd|berhad|pcl|jsc|"
    r"kk|lp|llc|ordinary|share|shares|class|adr|ads|gdr|reg|registered|bearer|and)\b")
FUND_RE = re.compile(r"\b(fund|fundo|fii|fiagro|investment trust|inv(estment)? tr|income trust|growth trust|"
                     r"opportunities trust|capital trust|equity trust|smaller companies trust|venture capital trust|"
                     r"vct|sicav|unit trust|trust units|closed[- ]end|imobili[aá]rio)\b", re.I)
DR_RE = re.compile(r"\b(adr|ads|gdr|depositary|depository)\b", re.I)


def _s(x) -> str:
    """Text value or "" (NaN is truthy, so `x or ""` would let it through)."""
    return x if isinstance(x, str) else ""


def name_key(name: str | None) -> str:
    if not isinstance(name, str) or not name:
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = NAME_NOISE.sub(" ", s)
    return re.sub(r"\s+", "", s)


def home_from_form(names: list[str], markets: set[str]) -> set[str]:
    for pat, homes in FORM_HOME:
        if any(pat.search(_s(n)) for n in names):
            hit = homes & markets
            if hit:
                return hit
    return set()


def explicit_secondary(row) -> str | None:
    """Market-specific foreign-listing boards, decided from the symbol or name alone."""
    sym, iso3, name = row["symbol"], row["iso3"], _s(row["name"])
    if iso3 == "GBR" and re.fullmatch(r"0[A-Z0-9]{3}\.L", sym):
        return "LSE international order book line (0XXX.L)"
    if iso3 == "BRA" and re.search(r"(31|32|33|34|35|39)\.SA$", sym):
        return "Brazilian depositary receipt (BDR, suffix 31-35/39)"
    if iso3 == "MEX" and not FORM_HOME[0][0].search(name):
        return "Mexican SIC foreign listing (no S.A.B./S.A. de C.V. form)"
    return None


def security_type(row) -> str:
    sym, iso3, name, industry = row["symbol"], row["iso3"], _s(row["name"]), _s(row.get("industry"))
    if iso3 == "BRA" and re.search(r"(31|32|33|34|35|39)\.SA$", sym) or DR_RE.search(name):
        return "Depositary receipt"
    if industry.startswith("REIT") or re.search(r"\bREIT\b", name):
        return "REIT"
    if FUND_RE.search(name) or (industry == "Asset Management" and re.search(r"\btrust\b", name, re.I)):
        return "Fund or trust"
    if industry == "Shell Companies":
        return "Shell / SPAC"
    if iso3 == "BRA":
        m = re.search(r"(\d+)\.SA$", sym)
        suf = m.group(1) if m else ""
        if suf == "11":
            return "Unit"
        if suf in {"4", "5", "6", "7", "8"}:
            return "Preferred"
    if iso3 == "KOR" and re.fullmatch(r"\d{5}[579]\.K[SQ]", sym):
        return "Preferred"
    if iso3 == "CHN" and re.fullmatch(r"(900\d{3}\.SS|200\d{3}\.SZ)", sym):
        return "B share"
    return "Common"


def mcap_clusters(rows: list[int], mcap: list) -> list[list[int]]:
    """Split one name group into companies: largest market cap first, then every row within 3x of it, repeated.
    Rows without a market cap cannot be verified and stay out (they keep their own primary listing)."""
    known = sorted((i for i in rows if pd.notna(mcap[i]) and mcap[i] > 0), key=lambda i: -mcap[i])
    out = []
    while known:
        anchor = mcap[known[0]]
        cl = [i for i in known if anchor / mcap[i] <= 3]
        out.append(cl)
        known = [i for i in known if i not in cl]
    return out


def listing_types(u: pd.DataFrame) -> pd.DataFrame:
    """Columns listing_type, primary_symbol, listing_rule for every row of the universe. Plain lists, not
    per-cell .loc writes: pandas 3 Arrow string columns rebuild the whole column on every cell write."""
    sym, iso, names = u["symbol"].tolist(), u["iso3"].tolist(), u["name"].tolist()
    fin = u["financial_currency"].tolist()
    # USD market cap: a cross-listing carries the same company market cap as its primary, a namesake does not
    mcap = (u["market_cap_usd"] if "market_cap_usd" in u else u["market_cap"]).tolist()
    n = len(sym)
    lt, prim, rule = ["primary"] * n, [None] * n, ["single market"] * n
    explicit = [explicit_secondary({"symbol": a, "iso3": b, "name": c}) for a, b, c in zip(sym, iso, names)]
    keys = [name_key(x) for x in names]
    # Base-ticker match (AAPL.SW -> AAPL) joins a name group when the names share a 5-letter prefix.
    us_key = {a: k for a, b, k in zip(sym, iso, keys) if b == "USA"}
    for i in range(n):
        if iso[i] != "USA":
            k2 = us_key.get(re.sub(r"\.[A-Z]+$", "", sym[i]))
            if k2 and keys[i] and keys[i][:5] == k2[:5]:
                keys[i] = k2
    groups: dict[str, list[int]] = defaultdict(list)
    for i, k in enumerate(keys):
        if k:
            groups[k].append(i)
    for key, idx in groups.items():
        if len({iso[i] for i in idx}) < 2:
            continue
        if len(key) < 4 and len({_s(names[i]).lower() for i in idx}) > 1:
            continue  # short keys (UBS, ABB) group only when the full names are identical
        free = [i for i in idx if explicit[i] is None]
        resolved = []  # (cluster market cap, primary row) of each resolved cluster
        for cl in mcap_clusters(free, mcap):
            markets = {iso[i] for i in cl}
            if len(markets) < 2:
                continue
            if markets == {"CHN", "HKG"}:  # A+H shares: two primary listings of one company
                for i in cl:
                    others = ", ".join(sym[j] for j in cl if iso[j] != iso[i])
                    rule[i] = f"A+H dual listing (both primary); other line {others}"
                continue
            home, how = home_from_form([names[i] for i in cl], markets), "legal form"
            if len(home) != 1:
                fins = [fin[i] for i in cl if isinstance(fin[i], str)]
                ccy = Counter(fins).most_common(1)[0][0] if fins else None
                by_ccy = {m for m in (home or markets) if LOCAL_CCY.get(m) == ccy}
                adr_trap = by_ccy == {"USA"} and any(NON_US_FORM.search(_s(names[i])) for i in cl)
                if len(by_ccy) == 1 and not adr_trap:
                    home, how = by_ccy, "reporting currency"
            if len(home) != 1:
                pool = (home or markets) - {"DEU"}
                home, how = (pool, "Xetra loses ties") if len(pool) == 1 else (set(), how)
            if len(home) != 1:
                for i in cl:
                    rule[i] = "multi-market, home unresolved"
                continue
            (h,) = home
            home_rows = [i for i in cl if iso[i] == h]
            top = max(mcap[i] for i in home_rows)
            # several lines of one company in its home market: the main line has the shortest symbol
            p = min((i for i in home_rows if mcap[i] >= 0.97 * top), key=lambda i: (len(sym[i]), sym[i]))
            resolved.append((mcap[p], p))
            for i in cl:
                if iso[i] == h:
                    rule[i] = f"home market by {how}"
                else:
                    lt[i], prim[i], rule[i] = "secondary", sym[p], f"home {h} by {how}, market cap within 3x"
        # explicit foreign-board lines (BDR, SIC, LSE 0XXX) point at the largest resolved company of their name
        if resolved:
            p = max(resolved)[1]
            for i in idx:
                if explicit[i] is not None:
                    prim[i] = sym[p]
    for i in range(n):
        if explicit[i]:
            lt[i], rule[i] = "secondary", explicit[i]
    return pd.DataFrame({"listing_type": lt, "primary_symbol": prim, "listing_rule": rule}, index=u.index)


# ---------------------------------------------------------------- sector and industry (Yahoo screener)

def fetch_sectors(data_dir: Path, exchanges: list[str] | None = None, pause: float = 0.6,
                  screen: Callable | None = None, log: Callable = print) -> pd.DataFrame:
    import yfinance as yf
    eq = yf.EquityQuery
    screen = screen or yf.screen
    exchanges = exchanges or [e for exs in EXCHANGES.values() for e in exs]
    tree = eq("eq", ["sector", "Technology"]).valid_values["industry"]
    rows = []
    for sector, industries in sorted(tree.items()):
        for industry in sorted(industries):
            q = eq("and", [eq("is-in", ["exchange", *exchanges]), eq("eq", ["industry", industry]),
                           eq("gt", ["intradaymarketcap", 0])])
            offset = 0
            while True:
                r = screen(q, offset=offset, size=250)
                got = r.get("quotes") or []
                rows += [{"symbol": x["symbol"], "sector": sector, "industry": industry} for x in got]
                offset += len(got)
                time.sleep(pause)
                if not got or offset >= int(r.get("total") or 0):
                    break
            log(f"{sector} / {industry}: {offset}")
    df = pd.DataFrame(rows).drop_duplicates("symbol").assign(as_of=date.today())
    path = equity_dir(data_dir) / "sectors.parquet"
    df.to_parquet(path, index=False)
    return df


# ---------------------------------------------------------------- size

def usd_per_unit(data_dir: Path, as_of: date) -> tuple[dict[str, float], dict[str, str]]:
    """USD per 1 unit of each currency from the stored Yahoo FX closes, last value on or before as_of."""
    from country_data.core.catalogue import load_series
    from country_data.core.store import Store
    store, rates, dates = Store(Path(data_dir)), {"USD": 1.0}, {"USD": str(as_of)}
    for s in load_series():
        if s.layer != "fx":
            continue
        m = re.match(r"([A-Z]{3}) per ([A-Z]{3})", s.unit)
        if not m:
            continue
        v = store.read(s)
        v = v[v.index <= pd.Timestamp(as_of)]
        if v.empty:
            continue
        num, den = m.groups()
        x, d = float(v.iat[-1]), str(v.index[-1].date())
        if num == "USD":
            rates[den], dates[den] = x, d
        elif den == "USD":
            rates[num], dates[num] = 1 / x, d
    return rates, dates


def size_bucket(usd: float | None) -> str:
    if usd is None or pd.isna(usd):
        return "Unknown size"
    return next(label for floor, label in SIZE_BUCKETS if usd >= floor)


def classify(data_dir: Path) -> pd.DataFrame:
    root = equity_dir(data_dir)
    u = pd.read_parquet(root / "company.parquet").reset_index(drop=True)
    sec_path = root / "sectors.parquet"
    if sec_path.exists():
        u = u.merge(pd.read_parquet(sec_path)[["symbol", "sector", "industry"]], on="symbol", how="left")
    else:
        u["sector"], u["industry"] = None, None
    u["sector"] = u["sector"].fillna("Unclassified")
    u["industry"] = u["industry"].fillna("Unclassified")
    u["security_type"] = u.apply(security_type, axis=1)
    as_of = pd.to_datetime(u["universe_as_of"]).max().date()
    rates, fx_dates = usd_per_unit(data_dir, as_of)
    u["market_cap_usd"] = u["market_cap"] * u["currency"].map(rates)  # marketCap is in major units
    u["fx_date"] = u["currency"].map(fx_dates)
    u = pd.concat([u, listing_types(u)], axis=1)
    u["size"] = u["market_cap_usd"].map(size_bucket)
    cols = ["symbol", "iso3", "exchange", "security_type", "listing_type", "primary_symbol", "listing_rule",
            "sector", "industry", "market_cap_usd", "size", "fx_date"]
    out = u[cols]
    out.to_parquet(root / "classification.parquet", index=False)
    return out


def summary(c: pd.DataFrame) -> pd.DataFrame:
    g = c.groupby("iso3", sort=False)
    return pd.DataFrame({
        "raw": g.size(),
        "primary_common": g.apply(lambda x: int(((x.listing_type == "primary") & (x.security_type == "Common")).sum())),
        "secondary": g.apply(lambda x: int((x.listing_type == "secondary").sum())),
        "funds_reits": g.apply(lambda x: int(x.security_type.isin(["Fund or trust", "REIT"]).sum())),
        "sector_unclassified": g.apply(lambda x: int((x.sector == "Unclassified").sum())),
        "size_unknown": g.apply(lambda x: int((x["size"] == "Unknown size").sum())),
    }).reset_index()
