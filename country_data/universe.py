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

Macro tier ([macro_tier] in config/universe.toml): every other economy in config/economies.toml (the World Bank country
list without aggregates, with UN M49 regions) gets the template's World Bank and IMF rows plus the BIS bulk and
uncertainty series the stored files hold, and BIS exchange and policy rates from the bulk files (WS_XRU, WS_CBPOL).
No market data or PortWatch for these.
`economies` (network) rewrites config/economies.toml from the World Bank country API and the UN M49 table.
"""
from __future__ import annotations

import json
import tomllib
from datetime import date
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config"
UNIVERSE = CONFIG / "universe.toml"
GENERATED = CONFIG / "series_universe.toml"
ECONOMIES = CONFIG / "economies.toml"
# not under curated/meta: every *.json there is read as one series' metadata
PROBES = Path(__file__).resolve().parent.parent / "data" / "curated" / "universe_probes.json"
PROBES_OLD = PROBES.parent / "meta" / "universe_probes.json"
TEMPLATE = "IDN"     # its World Bank and IMF rows are the template for every new market
JST_TEMPLATE = "DEU"
JST_MARKETS = {"BEL", "DNK", "ESP", "FIN", "NOR", "PRT"}  # JST R6 countries among possible new markets
ECB_CCY = {"AUD", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "GBP", "HKD", "HUF", "IDR", "ILS", "INR", "ISK", "JPY",
           "KRW", "MXN", "MYR", "NOK", "NZD", "PHP", "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD", "ZAR"}
# Areas with OECD monthly share prices (DF_FINMARK measure SHARE), probed 2026-12-08; the existing 20 are in series.toml
OECD_SHARE = {"AUS", "AUT", "BEL", "BGR", "BRA", "CAN", "CHE", "CHL", "CHN", "COL", "CRI", "CZE", "DEU", "DNK", "ESP",
              "EST", "FIN", "FRA", "GBR", "GRC", "HRV", "HUN", "IDN", "IND", "IRL", "ISL", "ISR", "ITA", "JPN", "KOR",
              "LTU", "LUX", "LVA", "MEX", "NLD", "NOR", "NZL", "POL", "PRT", "ROU", "RUS", "SVK", "SVN", "SWE", "TUR",
              "USA", "ZAF"}
# Euro members of the macro tier: BIS carries their pre-euro currency converted at the fixed rate
EURO_LEGACY = {"CYP": "CYP", "EST": "EEK", "HRV": "HRK", "LTU": "LTL", "LVA": "LVL", "MLT": "MTL", "PRT": "PTE",
               "SVK": "SKK", "SVN": "SIT"}
# BIS bulk series for every economy whose key the stored file holds (all tiers, the existing markets included):
# suffix -> (flow, key with {} for ISO2, name, unit, layer, kind)
BIS_ALL = {
    "CPI.M_INDEX": ("WS_LONG_CPI", "M.{}.628", "Consumer prices, monthly (BIS long series, 2010 = 100)", "index, 2010 = 100", "macro_monthly", "macro_indicator"),
    "CPI.M_YOY": ("WS_LONG_CPI", "M.{}.771", "Consumer price inflation, year on year, monthly (BIS long series)", "pct", "macro_monthly", "macro_indicator"),
    "FIN.CREDIT_NF_GDP": ("WS_TC", "Q.{}.C.A.M.770.A", "Credit to the non-financial sector (government, firms, households), % of GDP (BIS total credit)", "pct of GDP", "fin_cycle", "macro_indicator"),
    "FIN.CREDIT_HH_GDP": ("WS_TC", "Q.{}.H.A.M.770.A", "Credit to households and NPISHs, % of GDP (BIS total credit)", "pct of GDP", "fin_cycle", "macro_indicator"),
    "FIN.CREDIT_NFC_GDP": ("WS_TC", "Q.{}.N.A.M.770.A", "Credit to non-financial corporations, % of GDP (BIS total credit)", "pct of GDP", "fin_cycle", "macro_indicator"),
    "FIN.CREDIT_GOV_GDP": ("WS_TC", "Q.{}.G.A.N.770.A", "General government debt at nominal value, % of GDP (BIS total credit)", "pct of GDP", "fin_cycle", "macro_indicator"),
    "FIN.CREDIT_BANK_GDP": ("WS_TC", "Q.{}.P.B.M.770.A", "Bank credit to the private non-financial sector, % of GDP (BIS total credit)", "pct of GDP", "fin_cycle", "macro_indicator"),
    "CB.ASSETS_GDP": ("WS_CBTA", "Q.{}.B.XDF_R_B1GQ._Z.N", "Central bank total assets, % of GDP (BIS)", "pct of GDP", "fin_cycle", "macro_indicator"),
    "FIN.USD_CREDIT": ("WS_GLI", "Q.USD.{}.N.A.I.B.USD", "US dollar credit to non-banks (bank loans and debt securities), USD (BIS global liquidity)", "USD", "fin_cycle", "macro_indicator"),  # currency USD below
    "FIN.USD_CREDIT_YOY": ("WS_GLI", "Q.USD.{}.N.A.I.B.771", "US dollar credit to non-banks, year-on-year growth (BIS global liquidity)", "pct", "fin_cycle", "macro_indicator"),
}
# IMF SDMX (api.imf.org, keyless; probed 2026-12-08): one all-country download per entry, stored under data/raw/imf.
# suffix -> (dataflow, key pattern with the country left empty, name, unit, layer, kind). An empty dimension other
# than the country (MFS_MA's unit) is resolved per economy: national currency (XDC) first, else the first found.
IMF_ALL = {
    "IMF.CPI": ("CPI", ".CPI._T.IX.M", "Consumer price index, all items (IMF CPI)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_YOY": ("CPI", ".CPI._T.YOY_PCH_PA_PT.M", "Consumer price inflation, all items, year on year (IMF CPI)", "pct", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP01": ("CPI", ".CPI.CP01.IX.M", "Consumer prices: food and non-alcoholic beverages (IMF CPI, COICOP 1999 division 01)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP02": ("CPI", ".CPI.CP02.IX.M", "Consumer prices: alcoholic beverages and tobacco (IMF CPI, COICOP 1999 division 02)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP03": ("CPI", ".CPI.CP03.IX.M", "Consumer prices: clothing and footwear (IMF CPI, COICOP 1999 division 03)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP04": ("CPI", ".CPI.CP04.IX.M", "Consumer prices: housing, water, electricity, gas and other fuels (IMF CPI, COICOP 1999 division 04)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP05": ("CPI", ".CPI.CP05.IX.M", "Consumer prices: furnishings and household equipment (IMF CPI, COICOP 1999 division 05)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP06": ("CPI", ".CPI.CP06.IX.M", "Consumer prices: health (IMF CPI, COICOP 1999 division 06)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP07": ("CPI", ".CPI.CP07.IX.M", "Consumer prices: transport (IMF CPI, COICOP 1999 division 07)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP08": ("CPI", ".CPI.CP08.IX.M", "Consumer prices: communication (IMF CPI, COICOP 1999 division 08)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP09": ("CPI", ".CPI.CP09.IX.M", "Consumer prices: recreation and culture (IMF CPI, COICOP 1999 division 09)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP10": ("CPI", ".CPI.CP10.IX.M", "Consumer prices: education (IMF CPI, COICOP 1999 division 10)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP11": ("CPI", ".CPI.CP11.IX.M", "Consumer prices: restaurants and hotels (IMF CPI, COICOP 1999 division 11)", "index", "macro_monthly", "macro_indicator"),
    "IMF.CPI_CP12": ("CPI", ".CPI.CP12.IX.M", "Consumer prices: miscellaneous goods and services (IMF CPI, COICOP 1999 division 12)", "index", "macro_monthly", "macro_indicator"),
    "IMF.PPI": ("PPI", ".PPI.IX.M", "Producer price index (IMF PPI)", "index", "macro_monthly", "macro_indicator"),
    "IMF.WPI": ("PPI", ".WPI.IX.M", "Wholesale price index (IMF PPI)", "index", "macro_monthly", "macro_indicator"),
    "IMF.IP": ("PI", ".IND.IX.M", "Industrial production index (IMF production indexes)", "index", "macro_monthly", "macro_indicator"),
    "IMF.IP_SA": ("PI", ".IND.SA_IX.M", "Industrial production index, seasonally adjusted (IMF)", "index", "macro_monthly", "macro_indicator"),
    "IMF.IP_MFG": ("PI", ".C.IX.M", "Manufacturing production index (IMF)", "index", "macro_monthly", "macro_indicator"),
    "IMF.RESERVES": ("IL", ".TRGMV_REVS.USD.M", "Total reserves, gold at market value, USD (IMF International Liquidity)", "USD", "macro_monthly", "macro_indicator"),
    "IMF.RESERVES_XGOLD": ("IL", ".RXF11_REVS.USD.M", "Reserves excluding gold, USD (IMF International Liquidity)", "USD", "macro_monthly", "macro_indicator"),
    "IMF.EXPORTS_G": ("ITG", ".XG.FOB_USD.M", "Exports of goods, FOB, USD (IMF trade in goods)", "USD", "macro_monthly", "macro_indicator"),
    "IMF.IMPORTS_G": ("ITG", ".MG.CIF_USD.M", "Imports of goods, CIF, USD (IMF trade in goods)", "USD", "macro_monthly", "macro_indicator"),
    "IMF.MONEY_BROAD": ("MFS_MA", ".BM_MAI..M", "Broad money (IMF monetary aggregates)", "national currency", "macro_monthly", "macro_indicator"),
    "IMF.MONEY_BASE": ("MFS_MA", ".NDMBM_MAI..M", "Base money, national definition (IMF monetary aggregates)", "national currency", "macro_monthly", "macro_indicator"),
    "IMF.UNEMP": ("LS", ".U.PT.M", "Unemployment rate, monthly (IMF labor statistics)", "pct", "macro_monthly", "macro_indicator"),
    "IMF.UNEMP_Q": ("LS", ".U.PT.Q", "Unemployment rate, quarterly (IMF labor statistics)", "pct", "macro_quarterly", "macro_indicator"),
    "IMF.GDP_REAL_SA": ("QNEA", ".B1GQ.Q.SA.XDC.Q", "Real GDP, constant prices, seasonally adjusted, national currency (IMF quarterly accounts)", "national currency", "macro_quarterly", "macro_indicator"),
    "IMF.GDP_REAL_NSA": ("QNEA", ".B1GQ.Q.NSA.XDC.Q", "Real GDP, constant prices, not seasonally adjusted, national currency (IMF)", "national currency", "macro_quarterly", "macro_indicator"),
    "IMF.GDP_NOM": ("QNEA", ".B1GQ.V.NSA.XDC.Q", "Nominal GDP, current prices, not seasonally adjusted, national currency (IMF)", "national currency", "macro_quarterly", "macro_indicator"),
    "IMF.RATE_POLICY": ("MFS_IR", ".MFS166_RT_PT_A_PT.M", "Monetary policy-related interest rate (IMF MFS)", "pct", "rates", "rate_pct"),
    "IMF.RATE_DISCOUNT": ("MFS_IR", ".DISR_RT_PT_A_PT.M", "Discount rate (IMF MFS)", "pct", "rates", "rate_pct"),
    "IMF.RATE_MM": ("MFS_IR", ".MMRT_RT_PT_A_PT.M", "Money market rate (IMF MFS)", "pct", "rates", "rate_pct"),
    "IMF.RATE_IB3M": ("MFS_IR", ".IBRT_S3M_RT_PT_A_PT.M", "Interbank rate, 3 months (IMF MFS)", "pct", "rates", "rate_pct"),
    "IMF.RATE_TBILL": ("MFS_IR", ".GSTBILY_RT_PT_A_PT.M", "Treasury bill yield (IMF MFS)", "pct", "rates", "rate_pct"),
    "IMF.RATE_LENDING": ("MFS_IR", ".MFS162_RT_PT_A_PT.M", "Bank lending rate (IMF MFS)", "pct", "rates", "rate_pct"),
    "IMF.RATE_DEPOSIT": ("MFS_IR", ".MFS135_RT_PT_A_PT.M", "Bank deposit rate (IMF MFS)", "pct", "rates", "rate_pct"),
    "IMF.YLD_GOVT": ("MFS_IR", ".S13BOND_RT_PT_A_PT.M", "Government bond yield, national benchmark maturity (IMF MFS)", "pct", "yields", "yield_pct"),
    # MFS financial market prices (probed 2026-12-09): each country's own share index, nationally defined. Month-end
    # and monthly-average values are separate series and are never spliced: returns on averages are smoothed and
    # autocorrelated. A second source for Yahoo indices, and the only index for Morocco (and Pakistan to 2017).
    "IMF.SHARE_EOP": ("MFS_FMP", ".EQTS.EOP_IX.M", "Share price index, end of month (IMF MFS, national definition)", "index", "indices_monthly", "price_index"),
    "IMF.SHARE_AVG": ("MFS_FMP", ".EQTS.PA_IX.M", "Share price index, monthly average of daily values (IMF MFS, national definition)", "index", "indices_monthly", "price_index"),
    # Balance of payments (BOP dataflow, BPM6, probed 2026-12-11): quarterly, in US dollars (units, not millions).
    # Net financial flows are net acquisition of assets less net incurrence of liabilities (+ = net lending abroad).
    "IMF.BOP_CA": ("BOP", ".NETCD_T.CAB.USD.Q", "Current account balance, quarterly (IMF BOP, BPM6)", "USD", "macro_quarterly", "macro_indicator"),
    "IMF.BOP_GS": ("BOP", ".NETCD_T.GS.USD.Q", "Goods and services balance, quarterly (IMF BOP, BPM6)", "USD", "macro_quarterly", "macro_indicator"),
    "IMF.BOP_FA": ("BOP", ".NNAFANIL_T.FAB.USD.Q", "Financial account balance, net lending (+) / net borrowing (-), quarterly (IMF BOP)", "USD", "macro_quarterly", "macro_indicator"),
    "IMF.BOP_FDI": ("BOP", ".NNAFANIL_T.D_F.USD.Q", "Direct investment, net (assets less liabilities), quarterly (IMF BOP)", "USD", "macro_quarterly", "macro_indicator"),
    "IMF.BOP_PORT": ("BOP", ".NNAFANIL_T.P_F.USD.Q", "Portfolio investment, net (assets less liabilities), quarterly (IMF BOP)", "USD", "macro_quarterly", "macro_indicator"),
    "IMF.BOP_OTHER": ("BOP", ".NNAFANIL_T.O_F.USD.Q", "Other investment, net (assets less liabilities), quarterly (IMF BOP)", "USD", "macro_quarterly", "macro_indicator"),
}
# Exchanges' own main index (country_data/sources/exchidx.py), daily: a second source for Yahoo's TAIEX and the only
# local index for Iran. iso3 -> (suffix, source code, name, currency, kind)
EXCHANGE_INDEX = {
    "TWN": ("IDX.EXCH_TAIEX", "twse:TAIEX", "TAIEX, capitalisation-weighted all-share (TWSE, from 1999)", "TWD", "price_index"),
    # TEDPIX is the Tehran Exchange Dividend and Price Index: dividends reinvested, so a total return index
    "IRN": ("IDX.EXCH_TEDPIX", "tsetmc:32097828799138957", "TEDPIX, Tehran Stock Exchange all-share, dividends reinvested (total return; TSETMC, from 2008-12)", "IRR", "total_return_index"),
}
# Central banks' bulletin tables of the exchange's main index (country_data/sources/national.py), monthly: the only
# local index where neither Yahoo nor the IMF has one. iso3 -> (suffix, source, source code, name, currency, kind)
CENTRAL_BANK_INDEX = {
    "NGA": ("IDX.CBN_ASI", "cbn", "ASI", "NGX All-Share Index, end of month (Central Bank of Nigeria Statistical Bulletin, "
            "table A.19; from 1985)", "NGN", "price_index"),
}
# areas outside the World Bank list that the BIS reports
BIS_EXTRA_AREAS = {"EMU": "XM", "TWN": "TW"}
LANDLOCKED = {"AUT", "LUX", "CHE", "CZE", "HUN", "SVK"}  # no seaborne trade in PortWatch
BIS_BULK = {"FIN.RPP_REAL": ("WS_SPP", "Q.{}.R.628", "Residential property prices, real (BIS, 2010 = 100)", "index", "fin_cycle", "macro_indicator"),
            "FIN.CREDIT_GAP": ("WS_CREDIT_GAP", "Q.{}.P.A.C", "Credit-to-GDP gap, private non-financial sector (actual minus one-sided HP trend)", "pp of GDP", "fin_cycle", "macro_indicator"),
            "FIN.CREDIT_GDP": ("WS_CREDIT_GAP", "Q.{}.P.A.A", "Credit to private non-financial sector, % of GDP (BIS gap basis)", "pct of GDP", "fin_cycle", "macro_indicator"),
            "FIN.DSR": ("WS_DSR", "Q.{}.P", "Debt service ratio, private non-financial sector", "pct of income", "fin_cycle", "macro_indicator"),
            "EER.REAL_BROAD": ("WS_EER", "M.R.B.{}", "Real effective exchange rate, broad basket (BIS, 2020 = 100)", "index", "fx_eer", "eer_index"),
            "EER.NOMINAL_BROAD": ("WS_EER", "M.N.B.{}", "Nominal effective exchange rate, broad basket (BIS, 2020 = 100)", "index", "fx_eer", "eer_index"),
            # narrow basket: 27 economies from 1964, so the currency rule has a 10-year mean before the broad basket starts (1994)
            "EER.REAL_NARROW": ("WS_EER", "M.R.N.{}", "Real effective exchange rate, narrow basket (BIS, 2020 = 100; from 1964)", "index", "fx_eer", "eer_index")}
UNCERTAINTY = {"POL.WUI_Q": ("wui_q", "{}", "World Uncertainty Index (EIU country reports), quarterly", "index", "uncertainty_q"),
               "POL.WUI_M": ("wui_m", "{}", "World Uncertainty Index (EIU country reports), monthly", "index", "uncertainty_m"),
               "POL.GPR": ("gpr", "GPRC_{}", "Geopolitical Risk index, country (share of news articles)", "pct of articles", "uncertainty_m")}


def load() -> dict:
    return tomllib.loads(UNIVERSE.read_text())


def markets() -> list[dict]:
    return load()["market"]


def economies() -> list[dict]:
    """Every economy of the macro tier's source list (config/economies.toml), aggregates already excluded."""
    return tomllib.loads(ECONOMIES.read_text())["economy"] if ECONOMIES.exists() else []


def macro_tier() -> list[dict]:
    """Economies outside the GIFT City list and the top-50 markets: they get macro rows only."""
    have = {c["iso3"] for c in tomllib.loads((CONFIG / "countries.toml").read_text())["country"]}
    have |= {m["iso3"] for m in markets()}
    return [e for e in economies() if e["iso3"] not in have]


def probes() -> dict:
    path = PROBES if PROBES.exists() else PROBES_OLD
    return json.loads(path.read_text()) if path.exists() else {}


def _row(code, iso3, source, source_code, name, unit, ccy, kind):
    return [code, iso3, source, source_code, name, unit, ccy, kind]


def macro_rows(x: str, x2: str, template: dict[str, list], bulk_keys: dict[str, set],
               unc_cols: dict[str, set], ccy: str = "") -> dict[str, list]:
    """World Bank, IMF and JST rows copied from the template markets, plus the BIS bulk and uncertainty series the
    stored files hold, for one economy (ISO3 x, ISO2 x2)."""
    out: dict[str, list] = {}
    add = lambda layer, row: out.setdefault(layer, []).append(row)  # noqa: E731
    for layer, rows in template.items():
        for r in rows:
            if r[1] == TEMPLATE and r[2] in ("worldbank", "imf", "wbincome"):
                add(layer, [r[0].replace(TEMPLATE, x, 1), x, r[2], r[3].replace(TEMPLATE, x, 1), *r[4:]])
            elif r[1] == JST_TEMPLATE and r[2] == "jst" and x in JST_MARKETS:
                add(layer, [r[0].replace(JST_TEMPLATE, x, 1), x, "jst", r[3].replace(JST_TEMPLATE, x, 1), *r[4:]])
    for suffix, (flow, key, name, unit, layer, kind) in BIS_BULK.items():
        if x2 and key.format(x2) in bulk_keys.get(flow, ()):
            add(layer, _row(f"{x}.{suffix}", x, "bisbulk", f"{flow}:{key.format(x2)}", name, unit, "", kind))
    for suffix, (sheet, col, name, unit, layer) in UNCERTAINTY.items():
        if col.format(x) in unc_cols.get(sheet, ()):
            add(layer, _row(f"{x}.{suffix}", x, "uncertainty", f"{sheet}:{col.format(x)}", name, unit, "", "uncertainty_index"))
    if x in OECD_SHARE:
        add("indices_monthly", _row(f"{x}.IDX.OECD_SHARE", x, "oecd", f"{x}:SHARE",
                                    "Share price index, monthly (OECD from national sources, 2015 = 100)",
                                    "index, 2015 = 100", ccy, "price_index"))
    return out


def bis_rows(x: str, x2: str, bulk_keys: dict[str, set]) -> dict[str, list]:
    """Macro tier: BIS exchange rates per USD (daily and monthly average) and the central bank policy rate, from the
    BIS bulk files (WS_XRU, WS_CBPOL), for the keys they hold. Skips USD users (a constant 1) and euro users without
    a pre-euro series of their own (EUR/USD is already the euro area's)."""
    out: dict[str, list] = {}
    add = lambda layer, row: out.setdefault(layer, []).append(row)  # noqa: E731
    if not x2:
        return out
    keys = bulk_keys.get("WS_XRU", set())
    for ccy in sorted({k.split(".")[2] for k in keys if k.startswith(f"M.{x2}.") and k.endswith(".A")}):
        if ccy == "USD" or (ccy == "EUR" and x not in EURO_LEGACY):
            continue
        label = EURO_LEGACY.get(x, ccy) if ccy == "EUR" else ccy
        what = (f"EUR per USD, {x} series ({label} before the euro at the fixed rate; BIS" if ccy == "EUR"
                else f"{ccy} per USD (BIS")
        if f"D.{x2}.{ccy}.A" in keys:
            add("fx_bis", _row(f"{x}.FXB.USD{label}", x, "bisbulk", f"WS_XRU:D.{x2}.{ccy}.A", f"{what}, daily)",
                               f"{ccy} per USD", ccy, "fx_rate"))
        add("fx_bis_monthly", _row(f"{x}.FXBM.USD{label}", x, "bisbulk", f"WS_XRU:M.{x2}.{ccy}.A",
                                   f"{what}, monthly average)", f"{ccy} per USD", ccy, "fx_rate"))
    if f"M.{x2}" in bulk_keys.get("WS_CBPOL", set()):
        add("rates", _row(f"{x}.RATE.POLICY", x, "bisbulk", f"WS_CBPOL:M.{x2}", "Central bank policy rate", "pct", "",
                          "rate_pct"))
    return out


def bis_all_rows(x: str, x2: str, bulk_keys: dict[str, set]) -> dict[str, list]:
    """BIS_ALL series for one economy, plus its central bank's total assets in national currency (monthly), where
    the stored BIS bulk files hold the key."""
    out: dict[str, list] = {}
    if not x2:
        return out
    for suffix, (flow, key, name, unit, layer, kind) in BIS_ALL.items():
        if key.format(x2) in bulk_keys.get(flow, ()):
            out.setdefault(layer, []).append(_row(f"{x}.{suffix}", x, "bisbulk", f"{flow}:{key.format(x2)}", name, unit,
                                                  "USD" if unit == "USD" else "", kind))
    lcu = sorted(k for k in bulk_keys.get("WS_CBTA", ()) if k.startswith(f"M.{x2}.B.XDC.") and k.endswith(".N"))
    if lcu:
        ccy = lcu[0].split(".")[4]
        out.setdefault("macro_monthly", []).append(_row(f"{x}.CB.ASSETS", x, "bisbulk", f"WS_CBTA:{lcu[0]}",
                                                        "Central bank total assets, national currency, monthly (BIS)",
                                                        f"{ccy}", ccy, "macro_indicator"))
    return out


def currencies(bulk_keys: dict[str, set]) -> dict[str, str]:
    """ISO 4217 currency per economy: the top-50 markets' own entry, else the currency of its BIS exchange-rate key
    (M.<iso2>.<ccy>.A in WS_XRU); USD for the United States, EUR for the euro area."""
    by_iso2: dict[str, set] = {}
    for k in bulk_keys.get("WS_XRU", ()):
        f, area, ccy, coll = k.split(".")
        if f == "M" and coll == "A":
            by_iso2.setdefault(area, set()).add(ccy)
    out = {"USA": "USD", "EMU": "EUR", "TWN": "TWD"}
    for e in economies():
        c = by_iso2.get(e.get("iso2", ""), set())
        if len(c) == 1:
            out.setdefault(e["iso3"], next(iter(c)))
    for m in markets():
        out[m["iso3"]] = m["currency"]
    return out


def imf_keys() -> dict[tuple[str, str], dict[str, list[str]]]:
    """Series keys per IMF download, grouped by country (downloads a missing file)."""
    from .sources.official import _imf_bulk
    out = {}
    for flow, pattern, *_ in {(v[0], v[1]) for v in IMF_ALL.values()}:
        df = _imf_bulk(flow, pattern)
        keys = df.loc[df["OBS_VALUE"] != "", "KEY"].drop_duplicates()  # the files list empty keys with one blank row
        g: dict[str, list[str]] = {}
        for k in sorted(keys):
            g.setdefault(k.split(".", 1)[0], []).append(k)
        out[(flow, pattern)] = g
    return out


def imf_rows(x: str, keys: dict[tuple[str, str], dict[str, list[str]]], ccy: str = "") -> dict[str, list]:
    """IMF_ALL rows for one economy. Level series carry their currency: USD for USD amounts, the economy's own
    currency (ccy) for national-currency amounts, which also becomes their unit, and for share price indices (as the
    OECD indices do, so the INR view converts them like the Yahoo indices)."""
    out: dict[str, list] = {}
    for suffix, (flow, pattern, name, unit, layer, kind) in IMF_ALL.items():
        found = keys.get((flow, pattern), {}).get(x, [])
        if not found:
            continue
        key = next((k for k in found if ".XDC." in k), found[0])
        cur = "USD" if unit == "USD" or ".USD." in key else ccy if unit == "national currency" or kind == "price_index" else ""
        if unit == "national currency" and cur:
            unit = cur
        out.setdefault(layer, []).append(_row(f"{x}.{suffix}", x, "imfsdmx", f"{flow}:{pattern}:{key}", name, unit, cur, kind))
    return out


def market_rows(m: dict, template: dict[str, list], bulk_keys: dict[str, set], unc_cols: dict[str, set],
                found: dict) -> dict[str, list]:
    """Catalogue rows by layer for one new market."""
    x, x2, ccy = m["iso3"], m["iso2"], m["currency"]
    out = macro_rows(x, x2, template, bulk_keys, unc_cols, ccy)
    add = lambda layer, row: out.setdefault(layer, []).append(row)  # noqa: E731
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
    flows = {v[0] for v in BIS_BULK.values()} | {v[0] for v in BIS_ALL.values()} | {"WS_XRU", "WS_CBPOL"}
    return {flow: set(_bis_bulk(flow)["KEY"].unique()) for flow in flows}


def _unc_cols() -> dict[str, set]:
    from .sources.national import _uncertainty_sheet
    return {s: set(map(str, _uncertainty_sheet(s).columns)) for s in ("wui_q", "wui_m", "gpr")}


def build(log=print) -> dict[str, int]:
    template = {k: v["rows"] for k, v in tomllib.loads((CONFIG / "series.toml").read_text())["layers"].items()}
    bulk, unc, found = _bulk_keys(), _unc_cols(), probes()
    ccy_of = currencies(bulk)
    layers: dict[str, list] = {}
    for m in markets():
        for layer, rows in market_rows(m, template, bulk, unc, found).items():
            layers.setdefault(layer, []).extend(rows)
    for x, (suffix, code, name, ccy, kind) in EXCHANGE_INDEX.items():
        layers.setdefault("indices_broad", []).append(_row(f"{x}.{suffix}", x, "exchidx", code, name, "index points", ccy, kind))
    for x, (suffix, src, code, name, ccy, kind) in CENTRAL_BANK_INDEX.items():
        layers.setdefault("indices_monthly", []).append(_row(f"{x}.{suffix}", x, src, code, name, "index points", ccy, kind))
    tier = macro_tier()
    n_market = sum(len(v) for v in layers.values())
    for e in tier:
        for rows_by_layer in (macro_rows(e["iso3"], e.get("iso2", ""), template, bulk, unc, ccy_of.get(e["iso3"], "")),
                              bis_rows(e["iso3"], e.get("iso2", ""), bulk)):
            for layer, rows in rows_by_layer.items():
                layers.setdefault(layer, []).extend(rows)
    n_tier = sum(len(v) for v in layers.values()) - n_market
    areas = {e["iso3"]: e.get("iso2", "") for e in economies()} | BIS_EXTRA_AREAS
    for x, x2 in sorted(areas.items()):
        for layer, rows in bis_all_rows(x, x2, bulk).items():
            layers.setdefault(layer, []).extend(rows)
    n_bis = sum(len(v) for v in layers.values()) - n_market - n_tier
    imf = imf_keys()
    for e in economies():
        for layer, rows in imf_rows(e["iso3"], imf, ccy_of.get(e["iso3"], "")).items():
            layers.setdefault(layer, []).extend(rows)
    lines = ["# GENERATED by `python -m country_data universe build` from config/universe.toml and config/economies.toml;",
             "# do not edit by hand. Rows: the top-50 new markets, the macro tier, and BIS series for every economy.",
             f"# Built {date.today().isoformat()}. Layer frequencies come from config/series.toml.", ""]
    for layer, rows in layers.items():
        lines.append(f"[layers.{layer}]\nrows = [")
        lines += [f"  {json.dumps(r, ensure_ascii=False)}," for r in rows]
        lines.append("]\n")
    tmp = GENERATED.with_suffix(".tmp")  # atomic: other processes may be reading the catalogue
    tmp.write_text("\n".join(lines))
    tmp.replace(GENERATED)
    counts = {k: len(v) for k, v in layers.items()}
    n_imf = sum(counts.values()) - n_market - n_tier - n_bis
    log(f"universe: {n_market} series for {len(markets())} new markets, {n_tier} for {len(tier)} macro-tier economies, "
        f"{n_bis} BIS and {n_imf} IMF series for every economy -> {GENERATED.name}")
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


# World Bank economies that UN M49 does not list, placed by geography (as TWN is in regions.toml).
M49_GAPS = {"XKX": ("Europe", "Southern Europe", ""), "CHI": ("Europe", "Northern Europe", "Channel Islands")}
M49_URL = "https://unstats.un.org/unsd/methodology/m49/overview/"
WB_COUNTRIES_URL = "https://api.worldbank.org/v2/country?format=json&per_page=400"


def _m49_table(text: str) -> list[dict]:
    """Rows of the English table (id downloadTableEN) on the UN M49 overview page, keyed by its header."""
    from html.parser import HTMLParser

    class Table(HTMLParser):
        def __init__(self):
            super().__init__()
            self.rows, self.row, self.cell, self.inside = [], None, None, False

        def handle_starttag(self, tag, attrs):
            if tag == "table":
                self.inside = dict(attrs).get("id") == "downloadTableEN"
            elif self.inside and tag == "tr":
                self.row = []
            elif self.inside and tag in ("td", "th") and self.row is not None:
                self.cell = ""

        def handle_endtag(self, tag):
            if not self.inside:
                return
            if tag in ("td", "th") and self.cell is not None:
                self.row.append(self.cell.strip())
                self.cell = None
            elif tag == "tr" and self.row is not None:
                self.rows.append(self.row)
                self.row = None
            elif tag == "table":
                self.inside = False

        def handle_data(self, data):
            if self.cell is not None:
                self.cell += data

    p = Table()
    p.feed(text)
    head, *body = p.rows
    return [dict(zip(head, r)) for r in body if len(r) == len(head)]


def write_economies(log=print) -> int:
    """config/economies.toml: every World Bank economy (its aggregates dropped), with UN M49 region, sub-region and
    LDC/LLDC/SIDS flags, World Bank region and income group. Two requests."""
    import requests
    headers = {"User-Agent": "country-data-research-pipeline/0.1"}
    wb = requests.get(WB_COUNTRIES_URL, headers=headers, timeout=120)
    wb.raise_for_status()
    meta, rows = wb.json()
    if int(meta["pages"]) != 1:
        raise RuntimeError(f"World Bank country list has {meta['pages']} pages; raise per_page")
    m49 = requests.get(M49_URL, headers=headers, timeout=120)
    m49.raise_for_status()
    un = {r["ISO-alpha3 Code"]: r for r in _m49_table(m49.text) if r.get("ISO-alpha3 Code")}
    if len(un) < 240:
        raise RuntimeError(f"UN M49 table parsed to {len(un)} rows; the page layout may have changed")
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731  (TOML basic strings take JSON escapes)
    out = ["# GENERATED by `python -m country_data universe economies`; do not edit by hand.",
           f"# World Bank country list ({WB_COUNTRIES_URL}) without its aggregates (region id NA), joined on ISO3",
           f"# to the UN M49 table ({M49_URL}, English). Fetched {date.today().isoformat()}.",
           "# M49 does not list " + ", ".join(M49_GAPS) + "; they are placed by geography.", ""]
    n = 0
    for r in sorted(rows, key=lambda r: r["id"]):
        if r["region"]["id"] == "NA":
            continue
        x, u = r["id"], un.get(r["id"])
        region, sub, inter = ((u["Region Name"], u["Sub-region Name"], u["Intermediate Region Name"]) if u
                              else M49_GAPS.get(x, ("Unassigned", "Unassigned", "")))
        out += ["[[economy]]", f"iso3 = {q(x)}", f"iso2 = {q((u or {}).get('ISO-alpha2 Code') or r['iso2Code'])}",
                f"name = {q(r['name'])}", f"m49 = {q((u or {}).get('M49 Code', ''))}",
                f"region = {q(region)}", f"sub_region = {q(sub)}", f"intermediate_region = {q(inter)}",
                f"wb_region = {q(r['region']['value'].strip())}", f"income = {q(r['incomeLevel']['value'].strip())}",
                f"ldc = {str(bool(u and u['Least Developed Countries (LDC)'])).lower()}",
                f"lldc = {str(bool(u and u['Land Locked Developing Countries (LLDC)'])).lower()}",
                f"sids = {str(bool(u and u['Small Island Developing States (SIDS)'])).lower()}", ""]
        n += 1
    tmp = ECONOMIES.with_suffix(".tmp")
    tmp.write_text("\n".join(out))
    tmp.replace(ECONOMIES)
    log(f"economies: {n} World Bank economies ({sum(1 for r in rows if r['id'] in un)} matched to UN M49) "
        f"-> {ECONOMIES.name}")
    return n
