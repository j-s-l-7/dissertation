"""What the chat knows before it calls a tool: a store-wide atlas, and a focus brief for any one piece of data.

  python -m country_data atlas          # rebuild data/curated/atlas/atlas.md (the supervisor does this daily)

A model cannot be trained on this store here, so the chat gets the next best thing: every request carries the atlas
(an inventory of what is held, the latest reading of each country's key indicators, the scorecard, and how the
datasets link), and tools to fetch any detail. When the user asks from a particular series, company, country,
market cell or scorecard row, a focus brief built from the data is attached:
  isolation  the item on its own: definition, source and licence, coverage, history, latest values, quality
  context    the same, plus the data linked to it (same country's key indicators, its market and sector, peers,
             the scorecard, global drivers) and correlations, so it can be read within the broader picture
"""
from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import LOCAL_CCY

COUNTRIES = ["USA", "GBR", "FRA", "DEU", "CHE", "NLD", "ITA", "IRL", "EMU", "JPN", "HKG", "CHN", "TWN", "AUS", "KOR",
             "CAN", "BRA", "MEX", "IDN", "SGP", "SWE", "ISR", "ZAF", "SAU", "ARE", "VNM", "IND"]
KEY = [  # (label, code suffix, how to show)
    ("policy rate", "RATE.POLICY", "level"), ("10y yield", "YLD.10Y", "level"), ("CPI inflation", "MAC.CPI", "level"),
    ("GDP growth", "MAC.GDPGR", "level"), ("credit gap", "FIN.CREDIT_GAP", "level"), ("DSR", "FIN.DSR", "level"),
    ("REER vs 10y mean", "EER.REAL_BROAD", "vs10y"), ("uncertainty (WUI)", "POL.WUI_Q", "level"),
    ("geopolitical risk", "POL.GPR", "level"), ("port calls 1y", "AIS.PORTCALLS", "yoy30"),
]
GLOBAL = [("VIX", "USA.VOL.VIX"), ("Brent", "WLD.CMD.BRENT"), ("gold", "WLD.CMD.GOLD"), ("copper", "WLD.CMD.COPPER"),
          ("global GPR", "WLD.POL.GPR"), ("world port calls 1y", "WLD.AIS.PORTCALLS")]


def atlas_path(root: Path) -> Path:
    return Path(root) / "curated" / "atlas" / "atlas.md"


def _num(v, d=2) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "n/a"
    return f"{v:,.{d}f}"


def _series(data, code: str) -> pd.Series | None:
    if code not in data.codes:
        return None
    s = data.series(code).dropna()
    return s if len(s) else None


def reading(data, code: str, how: str = "level") -> tuple[float | None, str | None]:
    """(value, date) of a series' latest reading: the level, % vs its 10-year mean, or % change of the 30-day mean
    over a year."""
    s = _series(data, code)
    if s is None:
        return None, None
    s.index = pd.DatetimeIndex(s.index)
    last = s.index[-1]
    if how == "level":
        return float(s.iat[-1]), last.date().isoformat()
    if how == "vs10y":
        w = s[s.index > last - pd.DateOffset(years=10)]
        return float((s.iloc[-12:].mean() / w.mean() - 1) * 100), last.date().isoformat()
    if how == "yoy30":
        now = s[s.index > last - pd.Timedelta(days=30)].mean()
        then = s[(s.index > last - pd.DateOffset(years=1) - pd.Timedelta(days=30)) & (s.index <= last - pd.DateOffset(years=1))].mean()
        return (float((now / then - 1) * 100) if then and then > 0 else None), last.date().isoformat()
    raise ValueError(how)


def bench_code(data, iso3: str) -> str | None:
    for code, spec in data.catalogue.items():
        if spec.layer == "indices_broad" and spec.country_iso3 == iso3:
            return code
    return None


def equity_returns(data, code: str) -> dict:
    out = {}
    for ccy, inr in (("local", False), ("INR", True)):
        try:
            s, _ = data.values(code, inr)
        except Exception:  # noqa: BLE001
            continue
        s = s.dropna()
        if len(s) < 2:
            continue
        last = s.index[-1]
        a = s[s.index <= last - pd.DateOffset(years=1)]
        b = s[s.index <= last - pd.DateOffset(years=5)]
        if len(a):
            out[f"1y {ccy}"] = (s.iat[-1] / a.iat[-1] - 1) * 100
        if len(b):
            out[f"5y {ccy} p.a."] = ((s.iat[-1] / b.iat[-1]) ** 0.2 - 1) * 100
        out["as of"] = last.date().isoformat()
    return out


def card(data, iso3: str, scorecard: pd.DataFrame | None = None) -> dict:
    c: dict = {"iso3": iso3}
    b = bench_code(data, iso3)
    if b:
        c["index"] = b
        c.update({f"equity {k}": v for k, v in equity_returns(data, b).items()})
    ccy = LOCAL_CCY.get(iso3)
    if iso3 == "EMU":
        ccy = "EUR"
    if ccy and ccy != "USD":
        fx = data.per_usd(ccy, iso3)
        if fx is not None and len(fx.dropna()) > 260:
            fx = fx.dropna()
            fx.index = pd.DatetimeIndex(fx.index)
            prev = fx[fx.index <= fx.index[-1] - pd.DateOffset(years=1)]
            if len(prev):
                c[f"{ccy} per USD, 1y change %"] = (fx.iat[-1] / prev.iat[-1] - 1) * 100
    for label, suffix, how in KEY:
        v, d = reading(data, f"{iso3}.{suffix}", how)
        if v is not None:
            c[label] = v
            c[f"{label} date"] = d
    if scorecard is not None and len(scorecard):
        s = scorecard[scorecard["iso3"] == iso3].sort_values("year")
        if len(s):
            r = s.iloc[-1]
            from country_data.research.scorecard import RULES
            c["scorecard"] = f"{int(r['total']) if pd.notna(r['total']) else 'n/a'} ({int(r['year'])})"
            c["rules +"] = ",".join(x for x in RULES if r.get(x) == 1)
            c["rules -"] = ",".join(x for x in RULES if r.get(x) == -1)
    return c


def _card_line(c: dict) -> str:
    skip = {"iso3", "index", "equity as of"}
    parts = []
    for k, v in c.items():
        if k in skip or k.endswith(" date"):
            continue
        parts.append(f"{k} {_num(v, 1) if isinstance(v, (int, float, np.floating)) else v}")
    return f"- {c['iso3']}" + (f" [{c['index']}]" if "index" in c else "") + ": " + "; ".join(parts)


def build_atlas(root: Path, log=print) -> str:
    from country_data.core.catalogue import STAGES
    from country_data.app.company_browser import Companies
    from country_data.core.viewdata import Data
    root = Path(root)
    data = Data(root)
    meta = data.meta
    lines = [f"# Store atlas (built {date.today().isoformat()})", "",
             "## What is held (country series, by stage and layer)"]
    for st, (name, layers) in STAGES.items():
        m = meta[meta["layer"].isin(layers)]
        if len(m):
            lines.append(f"- Stage {st} {name}: {len(m)} series, {m['country_iso3'].nunique()} economies, "
                         f"{str(m['first_date'].min())[:4]}-{str(m['last_date'].max())[:10]}; layers "
                         + ", ".join(f"{l} ({int((m['layer'] == l).sum())})" for l in layers if (m['layer'] == l).any()))
    co = Companies(root)
    u = co.u
    lines += ["", "## Company data (stage 9)",
              f"- {len(u):,} companies ({int((u['status'] == 'Listed').sum()):,} listed, "
              f"{int((u['status'] == 'Delisted').sum()):,} delisted from exchange files), 25 markets."]
    g = u.groupby("iso3").agg(n=("symbol", "size"), med_1y=("ret_1y", "median"), mom=("mom_12_1", "median"),
                              comp=("compounder", lambda s: int((s == "Consistent compounder (US)").sum())))
    lines.append("- Per market (companies; median 1y return; median 12-1 momentum): " + "; ".join(
        f"{i} {int(r.n)}, {_num(r.med_1y * 100 if pd.notna(r.med_1y) else None, 0)}%, {_num(r.mom * 100 if pd.notna(r.mom) else None, 0)}%"
        for i, r in g.iterrows()))
    lines.append(f"- US consistent compounders (SEC figures): {int(g['comp'].sum())}.")
    sc_path = root / "curated" / "scorecard" / "scorecard.parquet"
    sc = pd.read_parquet(sc_path) if sc_path.exists() else None
    lines += ["", "## Country cards (latest readings; dates differ by series, the tools give exact dates)"]
    for iso3 in COUNTRIES:
        lines.append(_card_line(card(data, iso3, sc)))
    gl = []
    for label, code in GLOBAL:
        how = "yoy30" if "AIS" in code else "level"
        v, d = reading(data, code, how)
        if v is not None:
            gl.append(f"{label} {_num(v, 1)} ({d})")
    lines += ["", "## Global drivers", "- " + "; ".join(gl)]
    bt = root / "curated" / "scorecard" / "scorecard_backtest.parquet"
    if bt.exists():
        b = pd.read_parquet(bt)
        b = b[b["horizon_years"] == 3].sort_values("mean_rank_corr", ascending=False)
        lines += ["", "## Scorecard rules that have related to next-3-year equity returns (rank correlation, adj. t)",
                  "- " + "; ".join(f"{r.rule} {r.mean_rank_corr:+.2f} ({_num(r.t_stat_nw, 1)})" for r in b.itertuples())]
    dyp = root / "curated" / "dyads" / "dyad_year.parquet"
    if dyp.exists():
        dy = pd.read_parquet(dyp, columns=["a", "b", "year"])
        lines += ["", "## Country pairs (history for empirical game theory; tool country_pair_history)",
                  f"- {dy[['a', 'b']].drop_duplicates().shape[0] // 2} pairs among {dy['a'].nunique()} states, "
                  f"{dy['year'].min()}-{dy['year'].max()}: alliances (ATOP to 2018, COW to 2012), militarised disputes "
                  "(COW MIDs to 2014), interstate armed conflict (UCDP to 2025), UN General Assembly ideal-point "
                  "distance (to 2025), diplomatic representation (to 2005), defence cooperation (1980-2010), bilateral "
                  "trade (CEPII Gravity to 2021; IMF monthly 1960 to the latest month), trade agreements, WTO/EU, portfolio "
                  "and direct investment positions (IMF, 1997-2025), bank claims (BIS CBS, 1983-), cross-border bank claims and liabilities by bank location (BIS LBS, 1977-); per "
                  "state military capabilities (COW NMC v7, 1816-2022) and conflicts and deaths (UCDP, to 2025)."]
    rp = root / "curated" / "regimes" / "country_regimes.parquet"
    if rp.exists():
        pr = pd.read_parquet(rp).sort_values("month").groupby("iso3").tail(1)
        hot = pr[pr["p_high_vol"] > 0.5]["iso3"].tolist()
        lines += ["", "## Market regimes (tool market_regimes)",
                  f"- GARCH/GJR volatility, tail index and two-regime Markov switching for {pr['iso3'].nunique()} "
                  f"benchmark indices; now in the high-volatility regime: {', '.join(hot) if hot else 'none'}."]
    lines += ["", "## How the data links",
              "- Series codes are <ISO3>.<GROUP>.<NAME> (IND.RATE.POLICY, USA.FIN.CREDIT_GAP, WLD.AIS.CHOKE.SUEZ_CANAL).",
              "- Companies are Yahoo symbols (7203.T); delisted ones <ISO3>:<code>. A company's country links it to that "
              "country's series and scorecard; its sector to the market x sector returns; US companies to SEC figures, "
              "insider trades, earnings releases and FINRA short volume by ticker.",
              "- Equity aggregates are equal-weight/median only; the scorecard dates year t at 30 June of t+1.",
              "- Caveats: survivorship outside China/Taiwan; revised (not real-time) macro data in history; Brazil's "
              "delisted prices are raw; licences differ (Yahoo and Cboe personal use; JST non-commercial)."]
    text = "\n".join(lines)
    p = atlas_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    log(f"atlas: {len(text):,} characters, {len(COUNTRIES)} country cards -> {p}")
    return text


def load_atlas(root: Path) -> str:
    p = atlas_path(root)
    return p.read_text() if p.exists() else ""


# ---------------------------------------------------------------- focus briefs

def _series_summary(data, code: str) -> dict:
    spec = data.catalogue[code]
    s = data.series(code).dropna()
    s.index = pd.DatetimeIndex(s.index)
    out = {"code": code, "name": spec.name, "country": spec.country_iso3, "unit": spec.unit, "frequency": spec.freq,
           "source": spec.source, "licence": spec.licence, "layer": spec.layer, "observations": int(len(s))}
    if len(s):
        last = s.index[-1]
        out.update({"first": s.index[0].date().isoformat(), "last": last.date().isoformat(), "latest": float(s.iat[-1]),
                    "min": [float(s.min()), s.idxmin().date().isoformat()],
                    "max": [float(s.max()), s.idxmax().date().isoformat()],
                    "percentile_of_latest": float((s <= s.iat[-1]).mean() * 100)})
        for y in (1, 5, 10):
            prev = s[s.index <= last - pd.DateOffset(years=y)]
            if len(prev):
                out[f"change_{y}y"] = float(s.iat[-1] - prev.iat[-1])
                if prev.iat[-1] > 0 and s.iat[-1] > 0:
                    out[f"pct_change_{y}y"] = float((s.iat[-1] / prev.iat[-1] - 1) * 100)
    return out


def _monthly(data, item: str) -> pd.Series | None:
    """Month-end values of a series code, or of a company's adjusted close (EQ:<symbol>)."""
    try:
        if item.startswith("EQ:"):
            from country_data.app.company_browser import Companies
            p = Companies(data.root).prices(item[3:])
            if p is None:
                return None
            s = pd.Series(p["adj_close"], index=pd.to_datetime(p["dates"]))
        else:
            s = data.series(item)
    except Exception:  # noqa: BLE001
        return None
    s = s.dropna()
    s.index = pd.DatetimeIndex(s.index)
    return s.resample("ME").last().dropna()


def correlations(data, items: list[str], start: str | None = None, transform: str = "change") -> dict:
    """Pairwise correlation of monthly series: 'change' uses % changes for positive series (prices, indices) and
    differences otherwise; 'level' uses levels. Overlapping months only; at least 24."""
    cols = {}
    for it in items[:12]:
        s = _monthly(data, it)
        if s is None or len(s) < 24:
            continue
        if start:
            s = s[s.index >= pd.Timestamp(start)]
        if transform == "change":
            s = s.pct_change() if (s > 0).all() else s.diff()
        cols[it] = s
    df = pd.DataFrame(cols).dropna(how="all")
    if df.shape[1] < 2:
        raise LookupError("need at least two items with 24+ months of data")
    c = df.corr(min_periods=24)
    return {"transform": transform, "months": int(df.dropna().shape[0]), "first": str(df.index.min().date()),
            "last": str(df.index.max().date()), "matrix": {a: {b: (None if pd.isna(v) else round(float(v), 3))
                                                              for b, v in row.items()} for a, row in c.iterrows()}}


def related(tools, kind: str, ident: str) -> dict:
    """Data linked to an item: same country's key indicators, its market and peers, scorecard, global drivers."""
    data = tools.data()
    out: dict = {}
    if kind == "series":
        spec = data.catalogue.get(ident)
        if spec is None:
            raise LookupError(f"no series {ident}")
        iso3 = spec.country_iso3
        suffix = ident.split(".", 1)[1]
        same = [c for c in data.codes if c.startswith(f"{iso3}.") and c != ident]
        keys = [f"{iso3}.{k}" for _, k, _ in KEY if f"{iso3}.{k}" in data.codes and f"{iso3}.{k}" != ident]
        peers = sorted(c for c in data.codes if c.split(".", 1)[1] == suffix and c != ident)
        out = {"country_card": card(data, iso3), "same_country_key_series": keys,
               "same_indicator_other_countries": peers[:30], "other_series_of_country": len(same)}
        b = bench_code(data, iso3)
        items = [ident, *keys[:6], *([b] if b and b != ident else []), *[c for _, c in GLOBAL if c in data.codes][:3]]
        try:
            out["correlations"] = correlations(data, items)
        except LookupError:
            pass
    elif kind == "company":
        c = tools.companies()
        if c.by_symbol is None or ident not in c.by_symbol.index:
            raise LookupError(f"no company {ident}")
        row = c.by_symbol.loc[ident]
        iso3, sector, industry = row["iso3"], row["sector"], row["industry"]
        peers = c.u[(c.u["iso3"] == iso3) & (c.u["industry"] == industry) & (c.u["symbol"] != ident)]
        peers = peers.sort_values("market_cap_usd", ascending=False).head(8)
        out = {"country_card": card(data, iso3),
               "peers_same_industry": peers[["symbol", "name", "market_cap_usd", "ret_1y", "mom_12_1", "beta_36m",
                                             "vol_1y"]].to_dict("records")}
        m = tools.markets()
        try:
            ix = m.index(iso3, sector, "median", "local")
            out["sector_index_last_12_months"] = list(zip(ix["dates"][-12:], ix["values"][-12:]))
        except Exception:  # noqa: BLE001
            pass
        b = bench_code(data, iso3)
        items = [f"EQ:{ident}", *([b] if b else []), *[f"EQ:{p}" for p in peers["symbol"].head(3)]]
        try:
            out["correlations"] = correlations(data, items)
        except LookupError:
            pass
    elif kind in ("country", "scorecard", "market_sector"):
        iso3 = ident.split("|")[0]
        sc_path = tools.root / "curated" / "scorecard" / "scorecard.parquet"
        sc = pd.read_parquet(sc_path) if sc_path.exists() else None
        cards = {c: card(data, c, sc) for c in COUNTRIES}
        out = {"country_card": cards.get(iso3, card(data, iso3, sc)),
               "peer_cards": [v for k, v in cards.items() if k != iso3],
               "global": {label: reading(data, code, "yoy30" if "AIS" in code else "level")
                          for label, code in GLOBAL}}
    else:
        raise LookupError(f"unknown focus kind {kind}")
    return out


ISOLATION = ("Focus mode: THIS DATA ONLY. Explain the item on its own: what it measures, source and licence, "
             "coverage, how it has moved, where the latest value sits in its history, and quality caveats. Use other "
             "datasets only if the user asks.")
CONTEXT = ("Focus mode: WITH RELATED DATA. Explain the item and place it in the broader picture: compare it with the "
           "linked data in the brief (same country's indicators, its market, peers, scorecard, global drivers) and "
           "the correlations; call tools for more (correlations, related_data, get_series, company tools). Say "
           "which links are associations, not causes.")


def focus_brief(tools, focus: dict) -> str:
    """Text attached to a question asked from a particular piece of data."""
    import json
    kind, ident, mode = focus.get("kind"), str(focus.get("id") or ""), focus.get("mode", "isolation")
    data = tools.data()
    brief: dict = {"kind": kind, "id": ident}
    try:
        if kind == "series":
            brief["series"] = _series_summary(data, ident)
        elif kind == "company":
            brief["company"] = tools.company_detail(ident)
            try:
                brief["characteristics_last_6_months"] = tools.company_characteristics(ident)["rows"][-6:]
            except LookupError:
                pass
        elif kind == "country":
            sc_path = tools.root / "curated" / "scorecard" / "scorecard.parquet"
            brief["country_card"] = card(data, ident, pd.read_parquet(sc_path) if sc_path.exists() else None)
        elif kind == "market_sector":
            iso3, sector = ident.split("|", 1)
            brief["index"] = tools.market_index(iso3, sector, focus.get("stat", "median"), focus.get("ccy", "inr"))
        elif kind == "scorecard":
            iso3, rule, year = (ident.split("|") + [None, None])[:3]
            sc = tools.country_scorecard(int(year) if year else None, [iso3], include_backtest=True)
            sc["backtest"] = [b for b in sc.get("backtest", []) if b["rule"] in (rule, "total")]
            brief["scorecard"] = sc
            brief["rule"] = rule
        elif kind == "view":
            brief["view"] = focus.get("label")
        if mode == "context" and kind != "view":
            brief["related"] = related(tools, "country" if kind == "scorecard" else kind,
                                       ident if kind != "scorecard" else ident.split("|")[0])
    except LookupError as e:
        brief["error"] = str(e)
    from country_data.app.chat import _clean
    text = json.dumps(_clean(brief), ensure_ascii=False, separators=(",", ":"))
    if len(text) > 30000:
        text = text[:30000] + "...[truncated]"
    return f"{CONTEXT if mode == 'context' else ISOLATION}\n<focus label=\"{focus.get('label', ident)}\">\n{text}\n</focus>\n"


# ---------------------------------------------------------------- scope ladder: point -> stock -> ... -> whole study

SCOPES = ["point", "stock", "industry", "market", "economy", "region", "world"]
SCOPES_BY_KIND = {  # which rungs make sense for each kind of item, lowest first
    "price_point": ["point", "stock", "industry", "market", "economy", "region", "world"],
    "company": ["stock", "industry", "market", "economy", "region", "world"],
    "series_point": ["point", "series", "economy", "region", "world"],
    "series": ["series", "economy", "region", "world"],
    "market_sector": ["sector", "industry", "market", "economy", "region", "world"],
    "country": ["economy", "region", "world"],
    "scorecard": ["economy", "region", "world"],
    "view": ["world"],
}
SCOPE_TEXT = {
    "point": "Scope: THIS DATA POINT. Explain the single observation: its value, the move into it, how unusual it is, "
             "and what was happening that day (events, the market). Do not generalise beyond it unless asked.",
    "series": "Scope: THIS SERIES ON ITS OWN. Definition, source and licence, coverage, history, where the latest "
              "value sits, quality caveats. No other datasets unless asked.",
    "stock": "Scope: THE STOCK. Read the item as part of this company's own record: returns, risk, characteristics, "
             "fundamentals, disclosures.",
    "industry": "Scope: THE INDUSTRY. Compare with same-industry peers in the country (ranks, medians) and with the same "
                "industry in other countries.",
    "sector": "Scope: THE SECTOR ACROSS MARKETS. Compare this market x sector with the same sector in other markets.",
    "market": "Scope: THE COUNTRY'S STOCK MARKET. Compare with the benchmark index, the equal-weight market, sectors and "
              "breadth.",
    "economy": "Scope: THE COUNTRY'S ECONOMY. Relate it to the country's macro and financial conditions (rates, inflation, "
               "growth, credit cycle, currency, uncertainty, trade) and the scorecard; use the correlations given.",
    "region": "Scope: THE REGION. Compare with countries in the same UN region and sub-region: their cards, medians and "
              "market returns; say where this country stands.",
    "world": "Scope: THE WHOLE MULTI-COUNTRY STUDY. Place it among all economies in the store (ranks on each indicator) "
             "and against global drivers (VIX, oil, gold, copper, geopolitical risk, world trade); for relations "
             "between countries use country_pair_history (alliances, disputes, UN votes, trade).",
}


def regions_map() -> dict[str, dict]:
    from country_data.core.taxonomy import regions
    return regions()


def _company_row(tools, symbol: str):
    c = tools.companies()
    if c.by_symbol is None or symbol not in c.by_symbol.index:
        raise LookupError(f"no company {symbol}")
    return c, c.by_symbol.loc[symbol]


def level_point(tools, focus: dict) -> dict:
    data = tools.data()
    when = pd.Timestamp(focus.get("date")) if focus.get("date") else None
    if focus["kind"] == "series_point":
        s = data.series(focus["id"]).dropna()
        s.index = pd.DatetimeIndex(s.index)
        at = s[s.index <= when] if when is not None else s
        if at.empty:
            raise LookupError("no observation on or before that date")
        hist = at
        return {"series": focus["id"], "date": at.index[-1].date().isoformat(), "value": float(at.iat[-1]),
                "previous": [at.index[-2].date().isoformat(), float(at.iat[-2])] if len(at) > 1 else None,
                "percentile_in_history_to_then": float((hist <= at.iat[-1]).mean() * 100),
                "next_values": [[d.date().isoformat(), float(v)] for d, v in s[s.index > at.index[-1]].head(5).items()]}
    c, row = _company_row(tools, focus["id"])
    p = c.prices(focus["id"])
    if p is None:
        raise LookupError("no prices for this company")
    df = pd.DataFrame({"date": pd.to_datetime(p["dates"]), "close": p["close"], "adj": p["adj_close"],
                       "volume": p["volume"]}).set_index("date")
    at = df[df.index <= when] if when is not None else df
    if at.empty:
        raise LookupError("no price on or before that date")
    d = at.index[-1]
    i = df.index.get_loc(d)
    win = df.iloc[max(0, i - 251):i + 1]
    vol20 = df["volume"].iloc[max(0, i - 20):i].astype(float).mean()
    out = {"symbol": focus["id"], "date": d.date().isoformat(), "close": float(df["close"].iat[i]),
           "day_return": float(df["adj"].iat[i] / df["adj"].iat[i - 1] - 1) if i > 0 else None,
           "volume_vs_20d_avg": float(df["volume"].iat[i] / vol20) if vol20 and pd.notna(df["volume"].iat[i]) else None,
           "position_in_52w_range": float((df["adj"].iat[i] - win["adj"].min()) / (win["adj"].max() - win["adj"].min()))
           if win["adj"].max() > win["adj"].min() else None,
           "return_next_5d": float(df["adj"].iat[min(i + 5, len(df) - 1)] / df["adj"].iat[i] - 1) if i + 1 < len(df) else None,
           "return_next_20d": float(df["adj"].iat[min(i + 20, len(df) - 1)] / df["adj"].iat[i] - 1) if i + 1 < len(df) else None}
    b = bench_code(data, row["iso3"])
    if b:
        s = data.series(b).dropna()
        s.index = pd.DatetimeIndex(s.index)
        sb = s[s.index <= d]
        if len(sb) > 1 and sb.index[-1] == d:
            out["benchmark_day_return"] = [b, float(sb.iat[-1] / sb.iat[-2] - 1)]
    from country_data.equity.prices import action_path
    ap = action_path(tools.root, row["iso3"], focus["id"])
    if ap.exists():
        a = pd.read_parquet(ap)
        a["date"] = pd.to_datetime(a["date"])
        near = a[(a["date"] - d).abs() <= pd.Timedelta(days=3)]
        if len(near):
            out["corporate_actions_within_3_days"] = near.assign(date=near["date"].dt.date.astype(str)).to_dict("records")
    if row["iso3"] == "USA":
        cik = tools.financials().cik(focus["id"]) if tools.financials().ok else None
        ev = tools.root / "curated" / "equity" / "exchange" / "USA" / "sec_earnings_events.parquet"
        if cik and ev.exists():
            e = pd.read_parquet(ev, filters=[("cik", "==", cik)])
            e["event_day"] = pd.to_datetime(e["event_day"])
            near = e[(e["event_day"] - d).abs() <= pd.Timedelta(days=3)]
            if len(near):
                out["earnings_release_within_3_days"] = near[["filed", "accepted_et", "timing"]].to_dict("records")
    return out


def level_stock(tools, symbol: str) -> dict:
    out = {"company": tools.company_detail(symbol)}
    try:
        out["characteristics_last_6_months"] = tools.company_characteristics(symbol)["rows"][-6:]
    except LookupError:
        pass
    _, row = _company_row(tools, symbol)
    if row["iso3"] == "USA":
        try:
            ev = tools.us_company_events(symbol, months=12)
            out["us_events"] = {k: ev[k] for k in ("earnings_releases", "insider_monthly", "finra_short_monthly") if k in ev}
        except LookupError:
            pass
    return out


METRIC_COLS = ["market_cap_usd", "ret_1y", "ret_5y", "vol_1y", "max_drawdown", "mom_12_1", "beta_36m", "spread_ar_12m",
               "div_yield_ttm", "roe_5y"]


def level_industry(tools, symbol: str | None, iso3: str, industry: str | None, sector: str | None = None) -> dict:
    c = tools.companies()
    u = c.u[(c.u["status"] == "Listed") & (c.u["listing_type"] == "primary")]
    if industry:
        grp, label = u[u["industry"] == industry], industry
    else:
        grp, label = u[u["sector"] == sector], sector
    home = grp[grp["iso3"] == iso3]
    out = {"group": label, "companies_in_country": int(len(home)),
           "country_medians": {m: (None if pd.isna(v) else float(v)) for m, v in home[METRIC_COLS].median(numeric_only=True).items()},
           "largest_peers": home.sort_values("market_cap_usd", ascending=False).head(12)[["symbol", "name", *METRIC_COLS]].to_dict("records"),
           "same_group_other_countries": grp.groupby("iso3").agg(n=("symbol", "size"), median_ret_1y=("ret_1y", "median"),
                                                                 median_mom_12_1=("mom_12_1", "median")).reset_index().to_dict("records")}
    if symbol and symbol in set(home["symbol"]):
        me = home.set_index("symbol")
        out["percentile_within_country_group"] = {m: float((me[m] <= me.at[symbol, m]).mean() * 100)
                                                  for m in ("ret_1y", "mom_12_1", "vol_1y", "beta_36m", "market_cap_usd")
                                                  if pd.notna(me.at[symbol, m])}
    return out


def level_market(tools, iso3: str, symbol: str | None = None) -> dict:
    from country_data.equity.summaries import ALL_LISTED
    data, c, m = tools.data(), tools.companies(), tools.markets()
    out: dict = {}
    b = bench_code(data, iso3)
    if b:
        out["benchmark"] = {"code": b, **equity_returns(data, b)}
    try:
        ix = m.index(iso3, ALL_LISTED, "ew", "local")
        out["equal_weight_market_last_12_months"] = list(zip(ix["dates"][-13:], ix["values"][-13:]))
    except Exception:  # noqa: BLE001
        pass
    h = m.heatmap("1y", "median", "local")
    out["sectors_1y_median_local"] = {x["sector"]: x["value"] for x in h["cells"] if x["iso3"] == iso3}
    u = c.u[(c.u["iso3"] == iso3) & (c.u["status"] == "Listed") & (c.u["listing_type"] == "primary")]
    out["breadth"] = {"companies": int(len(u)), "share_up_1y": float((u["ret_1y"] > 0).mean()) if u["ret_1y"].notna().any() else None,
                      "share_above_52w_high_x0_9": float((u.get("high52", pd.Series(dtype=float)) > 0.9).mean()) if "high52" in u else None}
    out["market_medians"] = {k: (None if pd.isna(v) else float(v)) for k, v in u[METRIC_COLS].median(numeric_only=True).items()}
    if symbol and symbol in set(u["symbol"]):
        me = u.set_index("symbol")
        out["percentile_within_market"] = {k: float((me[k] <= me.at[symbol, k]).mean() * 100)
                                           for k in ("ret_1y", "mom_12_1", "vol_1y", "market_cap_usd") if pd.notna(me.at[symbol, k])}
    return out


def level_economy(tools, iso3: str, item: str | None = None) -> dict:
    data = tools.data()
    sc = tools.root / "curated" / "scorecard" / "scorecard.parquet"
    out = {"country_card": card(data, iso3, pd.read_parquet(sc) if sc.exists() else None)}
    trends = {}
    for label, suffix in (("GDP growth", "MAC.GDPGR"), ("CPI inflation", "MAC.CPI"), ("current account % GDP", "MAC.CA"),
                          ("govt debt % GDP", "MAC.GGDEBT"), ("private credit % GDP", "MAC.PRIVCREDIT")):
        s = _series(data, f"{iso3}.{suffix}")
        if s is not None:
            s.index = pd.DatetimeIndex(s.index)
            trends[label] = {str(d.year): round(float(v), 2) for d, v in s.iloc[-6:].items()}
    out["annual_trends"] = trends
    if item:
        ccy = LOCAL_CCY.get(iso3)
        drivers = [f"{iso3}.{k}" for k in ("RATE.POLICY", "YLD.10Y") if f"{iso3}.{k}" in data.codes]
        fx = next((c for c in data.codes if c.startswith(f"{iso3}.FXB.USD")), None)
        b = bench_code(data, iso3)
        items = [item, *([b] if b and b != item else []), *drivers, *([fx] if fx else [])]
        try:
            out["correlations_with_the_economy"] = correlations(data, items)
        except LookupError:
            pass
        out["currency"] = ccy
    return out


def level_region(tools, iso3: str) -> dict:
    data = tools.data()
    reg = regions_map()
    me = reg.get(iso3, {})
    same_sub = [c for c in COUNTRIES if reg.get(c, {}).get("sub_region") == me.get("sub_region")]
    same_reg = [c for c in COUNTRIES if reg.get(c, {}).get("region") == me.get("region")]
    cards = {c: card(data, c) for c in same_reg}
    num = pd.DataFrame(cards).T.apply(pd.to_numeric, errors="coerce").dropna(axis=1, how="all")
    out = {"region": me.get("region"), "sub_region": me.get("sub_region"), "sub_region_countries": same_sub,
           "region_countries": same_reg, "cards": list(cards.values()),
           "region_medians": {k: float(v) for k, v in num.median().items() if pd.notna(v)}}
    if iso3 in num.index:
        out["rank_in_region"] = {k: f"{int(num[k].rank(ascending=False)[iso3])} of {int(num[k].notna().sum())}"
                                 for k in num.columns if pd.notna(num.at[iso3, k])}
    return out


def level_world(tools, iso3: str | None, item: str | None = None) -> dict:
    data = tools.data()
    cards = {c: card(data, c) for c in COUNTRIES}
    num = pd.DataFrame(cards).T.apply(pd.to_numeric, errors="coerce").dropna(axis=1, how="all")
    out = {"all_country_cards": list(cards.values()),
           "global_drivers": {label: reading(data, code, "yoy30" if "AIS" in code else "level") for label, code in GLOBAL},
           "study_medians": {k: float(v) for k, v in num.median().items() if pd.notna(v)}}
    if iso3 and iso3 in num.index:
        out["rank_among_all"] = {k: f"{int(num[k].rank(ascending=False)[iso3])} of {int(num[k].notna().sum())}"
                                 for k in num.columns if pd.notna(num.at[iso3, k])}
    if item:
        items = [item, *[c for _, c in GLOBAL if c in data.codes and "AIS" not in c]]
        try:
            out["correlations_with_global_drivers"] = correlations(data, items)
        except LookupError:
            pass
    return out


def scoped_brief(tools, focus: dict) -> str:
    """The item, plus the comparison set for the chosen rung of the ladder."""
    import json
    from country_data.app.chat import _clean
    kind, ident = focus.get("kind"), str(focus.get("id") or "")
    rungs = SCOPES_BY_KIND.get(kind, ["world"])
    scope = focus.get("scope") if focus.get("scope") in rungs else rungs[0]
    data = tools.data()
    brief: dict = {"kind": kind, "id": ident, "scope": scope}
    try:
        symbol = ident if kind in ("price_point", "company") else None
        code = ident if kind in ("series", "series_point") else None
        if symbol:
            _, row = _company_row(tools, symbol)
            iso3, industry, sector = row["iso3"], row["industry"], row["sector"]
        elif code:
            spec = data.catalogue.get(code)
            if spec is None:
                raise LookupError(f"no series {code}")
            iso3, industry, sector = spec.country_iso3, None, None
        else:
            parts = ident.split("|")
            iso3, industry = parts[0], None
            sector = parts[1] if kind == "market_sector" and len(parts) > 1 else None
        item = f"EQ:{symbol}" if symbol else code
        # the item itself
        if kind in ("price_point", "series_point"):
            brief["point"] = level_point(tools, focus)
        if symbol and scope != "point":
            brief["stock"] = level_stock(tools, symbol) if scope == "stock" else {"company": tools.company_detail(symbol)["company"]}
        if code:
            brief["series"] = _series_summary(data, code)
        if kind == "market_sector":
            brief["market_sector_index"] = tools.market_index(iso3, sector, "median", "local")
        if kind == "scorecard":
            p = (ident.split("|") + [None, None])[:3]
            brief["scorecard"] = tools.country_scorecard(int(p[2]) if p[2] else None, [iso3], include_backtest=True)
            brief["rule"] = p[1]
        # the rung
        if scope in ("industry", "sector"):
            brief["industry"] = level_industry(tools, symbol, iso3, industry, sector)
        elif scope == "market":
            brief["market"] = level_market(tools, iso3, symbol)
        elif scope == "economy":
            brief["economy"] = level_economy(tools, iso3, item)
        elif scope == "region":
            brief["region"] = level_region(tools, iso3)
        elif scope == "world":
            brief["world"] = level_world(tools, iso3 if iso3 in COUNTRIES else None, item)
    except LookupError as e:
        brief["error"] = str(e)
    text = json.dumps(_clean(brief), ensure_ascii=False, separators=(",", ":"))
    if len(text) > 40000:
        text = text[:40000] + "...[truncated]"
    return f"{SCOPE_TEXT[scope]}\n<focus label=\"{focus.get('label', ident)}\" scope=\"{scope}\">\n{text}\n</focus>\n"
