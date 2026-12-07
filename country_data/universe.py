"""Coverage beyond the GIFT City list: the 50 largest stock markets (config/universe.toml).

`build` writes config/series_universe.toml: catalogue rows for each new market, copied from the templates the existing
markets use, keeping only series the source holds:
  - World Bank and IMF rows: every row of the template market (IDN) with the ISO3 swapped
  - BIS bulk (property prices, credit gap, debt service, effective exchange rates): only keys in the stored bulk files
  - uncertainty indices: only columns in the stored WUI / GPR files
  - BIS exchange rates (daily, monthly), BIS policy rate, IMF PortWatch: every market (a missing one fails at fetch)
  - OECD 3-month and 10-year rates (and the spread over US 10Y): OECD members
  - ECB reference rate: currencies the ECB quotes
  - Jordà-Schularick-Taylor long run: the markets in that database
  - Yahoo (broad index, USD FX, US-listed country ETF): only tickers `probe` found, never a guess
`probe` (network) asks Yahoo for each candidate ticker and screener code and stores what answered.
"""
from __future__ import annotations

import json
import tomllib
from datetime import date
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config"
UNIVERSE = CONFIG / "universe.toml"
GENERATED = CONFIG / "series_universe.toml"
PROBES = Path(__file__).resolve().parent.parent / "data" / "curated" / "meta" / "universe_probes.json"
TEMPLATE = "IDN"     # its World Bank and IMF rows are the template for every new market
JST_TEMPLATE = "DEU"
JST_MARKETS = {"BEL", "DNK", "ESP", "FIN", "NOR", "PRT"}  # JST R6 countries among possible new markets
ECB_CCY = {"AUD", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "GBP", "HKD", "HUF", "IDR", "ILS", "INR", "ISK", "JPY",
           "KRW", "MXN", "MYR", "NOK", "NZD", "PHP", "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD", "ZAR"}
LANDLOCKED = {"AUT", "LUX", "CHE", "CZE", "HUN", "SVK"}  # no seaborne trade in PortWatch
BIS_BULK = {"FIN.RPP_REAL": ("WS_SPP", "Q.{}.R.628", "Residential property prices, real (BIS, 2010 = 100)", "index", "fin_cycle", "macro_indicator"),
            "FIN.CREDIT_GAP": ("WS_CREDIT_GAP", "Q.{}.P.A.C", "Credit-to-GDP gap, private non-financial sector (actual minus one-sided HP trend)", "pp of GDP", "fin_cycle", "macro_indicator"),
            "FIN.CREDIT_GDP": ("WS_CREDIT_GAP", "Q.{}.P.A.A", "Credit to private non-financial sector, % of GDP (BIS gap basis)", "pct of GDP", "fin_cycle", "macro_indicator"),
            "FIN.DSR": ("WS_DSR", "Q.{}.P", "Debt service ratio, private non-financial sector", "pct of income", "fin_cycle", "macro_indicator"),
            "EER.REAL_BROAD": ("WS_EER", "M.R.B.{}", "Real effective exchange rate, broad basket (BIS, 2020 = 100)", "index", "fx_eer", "eer_index"),
            "EER.NOMINAL_BROAD": ("WS_EER", "M.N.B.{}", "Nominal effective exchange rate, broad basket (BIS, 2020 = 100)", "index", "fx_eer", "eer_index")}
UNCERTAINTY = {"POL.WUI_Q": ("wui_q", "{}", "World Uncertainty Index (EIU country reports), quarterly", "index", "uncertainty_q"),
               "POL.WUI_M": ("wui_m", "{}", "World Uncertainty Index (EIU country reports), monthly", "index", "uncertainty_m"),
               "POL.GPR": ("gpr", "GPRC_{}", "Geopolitical Risk index, country (share of news articles)", "pct of articles", "uncertainty_m")}


def load() -> dict:
    return tomllib.loads(UNIVERSE.read_text())


def markets() -> list[dict]:
    return load()["market"]


def probes() -> dict:
    return json.loads(PROBES.read_text()) if PROBES.exists() else {}


def _row(code, iso3, source, source_code, name, unit, ccy, kind):
    return [code, iso3, source, source_code, name, unit, ccy, kind]


def market_rows(m: dict, template: dict[str, list], bulk_keys: dict[str, set], unc_cols: dict[str, set],
                found: dict) -> dict[str, list]:
    """Catalogue rows by layer for one new market."""
    x, x2, ccy = m["iso3"], m["iso2"], m["currency"]
    out: dict[str, list] = {}
    add = lambda layer, row: out.setdefault(layer, []).append(row)  # noqa: E731
    for layer, rows in template.items():
        for r in rows:
            if r[1] == TEMPLATE and r[2] in ("worldbank", "imf"):
                add(layer, [r[0].replace(TEMPLATE, x, 1), x, r[2], r[3].replace(TEMPLATE, x, 1), *r[4:]])
            elif r[1] == JST_TEMPLATE and r[2] == "jst" and x in JST_MARKETS:
                add(layer, [r[0].replace(JST_TEMPLATE, x, 1), x, "jst", r[3].replace(JST_TEMPLATE, x, 1), *r[4:]])
    for suffix, (flow, key, name, unit, layer, kind) in BIS_BULK.items():
        if key.format(x2) in bulk_keys.get(flow, ()):
            add(layer, _row(f"{x}.{suffix}", x, "bisbulk", f"{flow}:{key.format(x2)}", name, unit, "", kind))
    for suffix, (sheet, col, name, unit, layer) in UNCERTAINTY.items():
        if col.format(x) in unc_cols.get(sheet, ()):
            add(layer, _row(f"{x}.{suffix}", x, "uncertainty", f"{sheet}:{col.format(x)}", name, unit, "", "uncertainty_index"))
    add("rates", _row(f"{x}.RATE.POLICY", x, "bis", x2, "Central bank policy rate", "pct", "", "rate_pct"))
    if m.get("oecd"):
        add("rates", _row(f"{x}.RATE.3M", x, "oecd", f"{x}:IR3TIB", "3-month interbank rate", "pct", "", "rate_pct"))
        add("yields", _row(f"{x}.YLD.10Y", x, "oecd", f"{x}:IRLT", "Long-term (10Y) government bond yield, monthly avg", "pct", "", "yield_pct"))
        add("credit", _row(f"{x}.SPR.10Y_UST", x, "derived", f"{x}.YLD.10Y - USA.YLD.10Y", "10Y yield spread over US 10Y", "pp", "", "spread_pp"))
    if ccy == "EUR":
        legacy = m["legacy"]
        add("fx_bis", _row(f"{x}.FXB.USD{legacy}", x, "bisxru", f"D:{x2}",
                           f"EUR per USD, {x} series ({legacy} before the euro at the fixed rate; BIS, daily)", "EUR per USD", "EUR", "fx_rate"))
    else:
        add("fx_bis", _row(f"{x}.FXB.USD{ccy}", x, "bisxru", f"D:{x2}", f"{ccy} per USD (BIS, daily)", f"{ccy} per USD", ccy, "fx_rate"))
        add("fx_bis_monthly", _row(f"{x}.FXBM.USD{ccy}", x, "bisxru", f"M:{x2}", f"{ccy} per USD (BIS, monthly average)", f"{ccy} per USD", ccy, "fx_rate"))
        if ccy in ECB_CCY:
            add("fx_official", _row(f"{x}.FXO.{ccy}EUR", x, "ecb", f"EXR/D.{ccy}.EUR.SP00.A", f"{ccy} per EUR (ECB reference rate)", f"{ccy} per EUR", ccy, "fx_rate"))
    if x not in LANDLOCKED:
        for f, nm, unit in (("portcalls", "Port calls, all cargo ships (IMF PortWatch, AIS)", "ships"),
                            ("import", "Seaborne imports, estimated (IMF PortWatch, AIS)", "metric tons"),
                            ("export", "Seaborne exports, estimated (IMF PortWatch, AIS)", "metric tons")):
            add("trade_ais", _row(f"{x}.AIS.{f.upper()}", x, "portwatch", f"trade:{x}:{f}", nm, unit, "", "alt_indicator"))
    p = found.get(x, {})
    if p.get("bench"):
        add("indices_broad", _row(f"{x}.IDX.MAIN", x, "yahoo", m["bench"], p["bench"], "index points", ccy, "price_index"))
    if p.get("fx") and ccy != "EUR":
        add("fx", _row(f"{x}.FX.USD{ccy}", x, "yahoo", f"{ccy}=X", f"USD/{ccy}", f"{ccy} per USD", ccy, "fx_rate"))
    if p.get("etf"):
        add("etf_country", _row(f"{x}.ETF.COUNTRY", x, "yahoo", m["etf"], p["etf"], "USD", "USD", "etf_total_return"))
    return out


def _bulk_keys() -> dict[str, set]:
    from .sources.official import _bis_bulk
    return {flow: set(_bis_bulk(flow)["KEY"].unique()) for flow in {v[0] for v in BIS_BULK.values()}}


def _unc_cols() -> dict[str, set]:
    from .sources.national import _uncertainty_sheet
    return {s: set(map(str, _uncertainty_sheet(s).columns)) for s in ("wui_q", "wui_m", "gpr")}


def build(log=print) -> dict[str, int]:
    template = {k: v["rows"] for k, v in tomllib.loads((CONFIG / "series.toml").read_text())["layers"].items()}
    bulk, unc, found = _bulk_keys(), _unc_cols(), probes()
    layers: dict[str, list] = {}
    for m in markets():
        for layer, rows in market_rows(m, template, bulk, unc, found).items():
            layers.setdefault(layer, []).extend(rows)
    lines = ["# GENERATED by `python -m country_data universe build` from config/universe.toml; do not edit by hand.",
             f"# Built {date.today().isoformat()}. Layer frequencies come from config/series.toml.", ""]
    for layer, rows in layers.items():
        lines.append(f"[layers.{layer}]\nrows = [")
        lines += [f"  {json.dumps(r, ensure_ascii=False)}," for r in rows]
        lines.append("]\n")
    tmp = GENERATED.with_suffix(".tmp")  # atomic: other processes may be reading the catalogue
    tmp.write_text("\n".join(lines))
    tmp.replace(GENERATED)
    counts = {k: len(v) for k, v in layers.items()}
    log(f"universe: {sum(counts.values())} series for {len(markets())} new markets -> {GENERATED.name}")
    return counts


def probe(log=print) -> dict:
    """Ask Yahoo for each candidate ticker and screener code; record names and listing counts that answered."""
    import yfinance as yf
    eq = yf.EquityQuery
    out = probes()
    for m in markets():
        x, rec = m["iso3"], out.setdefault(m["iso3"], {})
        for key, ticker in (("bench", m.get("bench")), ("etf", m.get("etf")),
                            ("fx", f"{m['currency']}=X" if m["currency"] != "EUR" else "")):
            if not ticker or rec.get(key):
                continue
            try:
                t = yf.Ticker(ticker)
                h = t.history(period="max", auto_adjust=False)
                if len(h) > 20:
                    info = t.info or {}
                    rec[key] = info.get("longName") or info.get("shortName") or ticker
                    rec[f"{key}_first"] = str(h.index.min().date())
                    rec[f"{key}_last"] = str(h.index.max().date())
            except Exception as e:  # noqa: BLE001
                log(f"  {x} {key} {ticker}: {type(e).__name__}")
        for ex in m.get("yahoo_exchanges", []):
            if f"listings_{ex}" in rec:
                continue
            try:  # one page of one row: only the total matters here
                r = yf.screen(eq("and", [eq("eq", ["exchange", ex]), eq("gt", ["intradaymarketcap", 0])]), size=1)
                rec[f"listings_{ex}"] = int(r.get("total") or 0)
            except Exception as e:  # noqa: BLE001
                log(f"  {x} exchange {ex}: {type(e).__name__}")
        log(f"  {x}: {rec}")
        PROBES.parent.mkdir(parents=True, exist_ok=True)
        PROBES.write_text(json.dumps(out, indent=1))
    return out
