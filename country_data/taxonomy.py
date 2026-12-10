"""Series taxonomy: domain > category > subcategory, plus facets, for every series in config/series.toml.

Explicit maps keyed on the code suffix (the part after the country, e.g. MAC.DEBT). A series the maps do not
cover raises KeyError, and a test checks every catalogue row, so a new row cannot slip in unclassified.

Sector series use the same 11 sectors as the company data (Yahoo / Morningstar), so one Sector filter means
the same thing for indices and companies. Each keeps its own scheme (GICS, ICB, TOPIX-17, Hang Seng) in
`native_scheme`.

Regions are UN M49 (config/regions.toml, fetched 2026-12-02). No developed/emerging label: MSCI's
classification page could not be fetched, and that label should come from a dated source, not memory.
"""
from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

from .catalogue import CONFIG, STAGES
from .store import Series

D_EQ, D_FX, D_CMD, D_RATES, D_MACRO, D_POL, D_GEO = (
    "Equity markets", "Currencies", "Commodities", "Interest rates and credit", "Macroeconomy",
    "Politics and governance", "Geography")

BROAD = {  # suffix -> subcategory (index coverage)
    **dict.fromkeys(["IDX.SPX", "IDX.DJI", "IDX.NDX", "IDX.UKX", "IDX.CAC", "IDX.DAX", "IDX.SMI", "IDX.AEX",
                     "IDX.FTSEMIB", "IDX.NKY", "IDX.HSI", "IDX.HSCEI", "IDX.AS51", "IDX.MEXBOL", "IDX.STI",
                     "IDX.NIFTY", "IDX.SENSEX", "IDX.OMXS30", "IDX.TA125", "IDX.IBOV"], "Large cap"),
    **dict.fromkeys(["IDX.RUT", "IDX.MCX"], "Mid and small cap"),
    "IDX.MAIN": "Main market benchmark (top-50 markets; coverage in the series name)",
    **dict.fromkeys(["IDX.IXIC", "IDX.ISEQ", "IDX.SHCOMP", "IDX.TWSE", "IDX.KOSPI", "IDX.TSX", "IDX.JCI",
                     "IDX.EXCH_TAIEX", "IDX.EXCH_TEDPIX"],
                    "All-share or composite"),
    **dict.fromkeys(["IDX.SX5E", "IDX.SXXP"], "Regional (multi-country)"),
}
SECTOR = {  # suffix -> (Yahoo sector, industry detail)
    "SEC.ENERGY": ("Energy", "Energy"), "SEC.OILGAS": ("Energy", "Oil and gas"),
    "SEC.MATER": ("Basic Materials", "Materials"), "SEC.BASICRES": ("Basic Materials", "Basic resources"),
    "SEC.CHEM": ("Basic Materials", "Chemicals"), "SEC.STEEL": ("Basic Materials", "Steel and non-ferrous metals"),
    "SEC.GOLD": ("Basic Materials", "Gold"),
    "SEC.INDU": ("Industrials", "Industrial goods and services"), "SEC.CONSTR": ("Industrials", "Construction and materials"),
    "SEC.MACH": ("Industrials", "Machinery"), "SEC.TRANSP": ("Industrials", "Transportation and logistics"),
    "SEC.WHOLE": ("Industrials", "Commercial and wholesale trade"),
    "SEC.COMIND": ("Industrials", "Commerce and industry (mixed)"),
    "SEC.CONDISC": ("Consumer Cyclical", "Consumer discretionary"), "SEC.AUTOS": ("Consumer Cyclical", "Automobiles and parts"),
    "SEC.RETAIL": ("Consumer Cyclical", "Retail trade"),
    "SEC.CONSTAP": ("Consumer Defensive", "Consumer staples"), "SEC.FOODBEV": ("Consumer Defensive", "Food and beverage"),
    "SEC.FOODS": ("Consumer Defensive", "Foods"),
    "SEC.HEALTH": ("Healthcare", "Health care"), "SEC.PHARMA": ("Healthcare", "Pharmaceuticals"),
    "SEC.FIN": ("Financial Services", "Financials"), "SEC.BANKS": ("Financial Services", "Banks"),
    "SEC.FINSVC": ("Financial Services", "Financial services"), "SEC.INSUR": ("Financial Services", "Insurance"),
    "SEC.FINEXB": ("Financial Services", "Financials ex banks"),
    "SEC.IT": ("Technology", "Information technology"), "SEC.TECH": ("Technology", "Technology"),
    "SEC.ELEC": ("Technology", "Electric appliances and precision"), "SEC.ITSVC": ("Technology", "IT and services"),
    "SEC.COMM": ("Communication Services", "Communication services"),
    "SEC.TELECOM": ("Communication Services", "Telecommunications"),
    "SEC.UTIL": ("Utilities", "Utilities"), "SEC.POWER": ("Utilities", "Electric power and gas"),
    "SEC.REALEST": ("Real Estate", "Real estate"), "SEC.PROP": ("Real Estate", "Properties"),
}
SECTOR_SCHEME = {"USA": "GICS (Select Sector SPDR ETFs)", "EMU": "ICB (STOXX Europe 600 ETFs)",
                 "JPN": "TOPIX-17 (ETFs)", "HKG": "Hang Seng sub-indices", "CAN": "GICS (S&P/TSX capped ETFs)"}
COMMODITY = {  # suffix after CMD./CMDM. -> (category, subcategory)
    "WTI": ("Energy", "Crude oil"), "BRENT": ("Energy", "Crude oil"), "NATGAS": ("Energy", "Natural gas and LNG"),
    "GASEU": ("Energy", "Natural gas and LNG"), "LNGJP": ("Energy", "Natural gas and LNG"), "COAL": ("Energy", "Coal"),
    "GOLD": ("Precious metals", "Gold"), "SILVER": ("Precious metals", "Silver"),
    "COPPER": ("Industrial metals", "Base metals"), "ALUM": ("Industrial metals", "Base metals"),
    "NICKEL": ("Industrial metals", "Base metals"), "ZINC": ("Industrial metals", "Base metals"),
    "IRONORE": ("Industrial metals", "Iron ore"),
    "WHEAT": ("Agriculture", "Grains"), "CORN": ("Agriculture", "Grains"), "MAIZE": ("Agriculture", "Grains"),
    "RICE": ("Agriculture", "Grains"), "SOY": ("Agriculture", "Oilseeds and vegetable oils"),
    "PALMOIL": ("Agriculture", "Oilseeds and vegetable oils"), "SUGAR": ("Agriculture", "Softs"),
    "COTTON": ("Agriculture", "Softs"), "COFFEE": ("Agriculture", "Softs"),
    "GSCI": ("Broad commodity index", "Broad index"),
}
G10 = {"USD", "EUR", "JPY", "GBP", "CHF", "AUD", "CAD", "SEK", "NOK", "NZD"}
USD_PEGS = {"HKD", "SAR", "AED"}  # HKD linked rate (7.75-7.85), SAR 3.75, AED 3.6725
FIXED = {  # suffix -> (domain, category, subcategory, facet extras)
    "IDX.OECD_SHARE": (D_EQ, "Broad market index", "All-share index, monthly (OECD, national sources)", {}),
    "IMF.SHARE_EOP": (D_EQ, "Broad market index", "Share prices, end of month (IMF, national definition)", {}),
    "IMF.SHARE_AVG": (D_EQ, "Broad market index", "Share prices, monthly average (IMF, national definition)", {}),
    "IDX.CBN_ASI": (D_EQ, "Broad market index", "All-share index, end of month (central bank bulletin)", {}),
    "RATE.POLICY": (D_RATES, "Short-term rates", "Central bank policy rate", {}),
    "RATE.SELIC_D": (D_RATES, "Short-term rates", "Central bank policy rate", {}),
    "RATE.3M": (D_RATES, "Short-term rates", "3-month interbank rate", {}),
    "YLD.10Y": (D_RATES, "Government bond yields", "10-year", {"tenor": "10Y"}),
    "YLD.10Y_D": (D_RATES, "Government bond yields", "10-year", {"tenor": "10Y"}),
    "YLD.10Y_AAA": (D_RATES, "Government bond yields", "10-year", {"tenor": "10Y"}),
    "YLD.2Y_D": (D_RATES, "Government bond yields", "2-year", {"tenor": "2Y"}),
    "SPR.10Y_UST": (D_RATES, "Sovereign spreads", "10-year spread over US Treasury", {"tenor": "10Y"}),
    "ETF.COUNTRY": (D_EQ, "Country ETF (US-listed, USD)", "Single-country ETF", {}),
    "POL.WGI_VA": (D_POL, "Governance (World Bank WGI)", "Voice and accountability", {}),
    "POL.WGI_PV": (D_POL, "Governance (World Bank WGI)", "Political stability", {}),
    "POL.WGI_GE": (D_POL, "Governance (World Bank WGI)", "Government effectiveness", {}),
    "POL.WGI_RQ": (D_POL, "Governance (World Bank WGI)", "Regulatory quality", {}),
    "POL.WGI_RL": (D_POL, "Governance (World Bank WGI)", "Rule of law", {}),
    "POL.WGI_CC": (D_POL, "Governance (World Bank WGI)", "Control of corruption", {}),
    "POL.EPU": (D_POL, "Policy uncertainty", "Economic Policy Uncertainty (news-based)", {}),
    "GEO.LAND": (D_GEO, "Land", "Land area", {}),
    "GEO.ARABLE": (D_GEO, "Land use", "Arable land", {}),
    "GEO.FOREST": (D_GEO, "Land use", "Forest area", {}),
    "GEO.RESRENT": (D_GEO, "Natural resources", "Resource rents", {}),
    "GEO.WATER": (D_GEO, "Natural resources", "Freshwater", {}),
    "GEO.DENSITY": (D_GEO, "Population geography", "Population density", {}),
    "MAC.POP": (D_MACRO, "Demographics", "Population size", {}),
    "MAC.AGE65": (D_MACRO, "Demographics", "Age structure", {}),
    "MAC.AGE0014": (D_MACRO, "Demographics", "Age structure", {}),
    "MAC.OLDDEP": (D_MACRO, "Demographics", "Dependency ratio", {}),
    "MAC.GDPPC": (D_MACRO, "Output and income", "Income level", {}),
    "MAC.GDPGR": (D_MACRO, "Output and income", "Real growth", {}),
    "MAC.CPI": (D_MACRO, "Prices", "Consumer inflation", {}),
    "MAC.UNEMP": (D_MACRO, "Labour", "Unemployment", {}),
    "MAC.CA": (D_MACRO, "External sector", "Current account", {}),
    "MAC.TRADE": (D_MACRO, "External sector", "Trade openness", {}),
    "MAC.DEBT": (D_MACRO, "Public finance", "Government debt", {"gov_level": "Central government"}),
    "MAC.GGDEBT": (D_MACRO, "Public finance", "Government debt", {"gov_level": "General government"}),
    "MAC.PUBDEBT_LR": (D_MACRO, "Public finance", "Government debt", {"gov_level": "Public sector, long run (mixed)"}),
    "MAC.FISCAL": (D_MACRO, "Public finance", "Fiscal balance", {"gov_level": "Central government"}),
    "MAC.GGBAL": (D_MACRO, "Public finance", "Fiscal balance", {"gov_level": "General government"}),
    "MAC.PRIMBAL_LR": (D_MACRO, "Public finance", "Primary balance", {"gov_level": "Public sector, long run (mixed)"}),
    "POL.WUI_Q": (D_POL, "Policy uncertainty", "World Uncertainty Index (EIU reports)", {}),
    "POL.WUI_M": (D_POL, "Policy uncertainty", "World Uncertainty Index (EIU reports)", {}),
    "POL.TPU": (D_POL, "Policy uncertainty", "Trade Policy Uncertainty (news-based)", {}),
    "POL.GPR": (D_POL, "Geopolitical risk", "Geopolitical Risk index (news-based)", {}),
    "VOL.VIX": (D_EQ, "Implied volatility index", "S&P 500, 30-day", {}),
    "VOL.VIX9D": (D_EQ, "Implied volatility index", "S&P 500, 9-day", {}),
    "VOL.VIX3M": (D_EQ, "Implied volatility index", "S&P 500, 3-month", {}),
    "VOL.VVIX": (D_EQ, "Implied volatility index", "Volatility of VIX", {}),
    "VOL.VXEEM": (D_EQ, "Implied volatility index", "Emerging markets (ETF)", {}),
    "VOL.OVX": (D_CMD, "Implied volatility index", "Crude oil (ETF)", {}),
    "VOL.GVZ": (D_CMD, "Implied volatility index", "Gold (ETF)", {}),
    "MAC.WAPOP": (D_MACRO, "Demographics", "Working-age population", {}),
    "MAC.GDPPC_KD": (D_MACRO, "Output and income", "Income level, real (constant US$)", {}),
    "MAC.GDPPC_PPP": (D_MACRO, "Output and income", "Income level, PPP", {}),
    "MAC.GINI": (D_MACRO, "Distribution", "Income inequality (Gini)", {}),
    "MAC.REER_WB": (D_FX, "Effective exchange rate (IMF via World Bank)", "Real, annual", {}),
    "MAC.GFCF": (D_MACRO, "Investment and industry", "Investment share", {}),
    "MAC.MANUF": (D_MACRO, "Investment and industry", "Manufacturing share", {}),
    "MAC.GOVCONS": (D_MACRO, "Public finance", "Government consumption", {}),
    "MAC.PRIVCREDIT": (D_MACRO, "Money and credit", "Private credit", {}),
    "MAC.FDI": (D_MACRO, "External sector", "FDI inflows", {}),
    "MAC.FLFP": (D_MACRO, "Labour", "Female participation", {}),
    "MAC.EXPORTS": (D_MACRO, "External sector", "Exports", {}),
    "MAC.NGDP_USD": (D_MACRO, "Output and income", "Nominal GDP (USD)", {}),
    # IMF World Economic Outlook (DataMapper): a second source for the World Bank rows, and the only one for Taiwan
    "MAC.INCOME_GROUP": (D_MACRO, "Output and income", "Income group (World Bank classification)", {}),
    "WEO.GDPGR": (D_MACRO, "Output and income", "Real growth", {}),
    "WEO.CPI": (D_MACRO, "Prices", "Consumer inflation", {}),
    "WEO.CA": (D_MACRO, "External sector", "Current account", {}),
    "WEO.UNEMP": (D_MACRO, "Labour", "Unemployment", {}),
    "WEO.POP": (D_MACRO, "Demographics", "Population size", {}),
    "WEO.GDP_USD": (D_MACRO, "Output and income", "Nominal GDP (USD)", {}),
    "WEO.GDPPC_USD": (D_MACRO, "Output and income", "Income level", {}),
    "WEO.GDPPC_PPP": (D_MACRO, "Output and income", "Income level, PPP", {}),
    "EER.REAL_BROAD": (D_FX, "Effective exchange rate (BIS)", "Real, broad basket", {}),
    "EER.NOMINAL_BROAD": (D_FX, "Effective exchange rate (BIS)", "Nominal, broad basket", {}),
    "EER.REAL_NARROW": (D_FX, "Effective exchange rate (BIS)", "Real, narrow basket", {}),
    "FIN.RPP_REAL": (D_MACRO, "Property prices (BIS)", "Residential, real", {}),
    "LR.RGDPPC": (D_MACRO, "Long-run history (JST, 1870+)", "Real GDP per capita", {}),
    "LR.CPI": (D_MACRO, "Long-run history (JST, 1870+)", "Consumer price index", {}),
    "LR.STIR": (D_MACRO, "Long-run history (JST, 1870+)", "Short-term interest rate", {}),
    "LR.LTRATE": (D_MACRO, "Long-run history (JST, 1870+)", "Long-term interest rate", {}),
    "LR.HPNOM": (D_MACRO, "Long-run history (JST, 1870+)", "House prices, nominal index", {}),
    "LR.CREDIT_GDP": (D_MACRO, "Long-run history (JST, 1870+)", "Bank loans to non-financial private sector, % of GDP", {}),
    "LR.DEBT_GDP": (D_MACRO, "Long-run history (JST, 1870+)", "Public debt, % of GDP", {}),
    "LR.EQ_TR": (D_MACRO, "Long-run history (JST, 1870+)", "Equity total return, nominal", {}),
    "LR.BOND_TR": (D_MACRO, "Long-run history (JST, 1870+)", "Government bond total return, nominal", {}),
    "LR.HOUSING_TR": (D_MACRO, "Long-run history (JST, 1870+)", "Housing total return, nominal", {}),
    "LR.CRISIS": (D_MACRO, "Long-run history (JST, 1870+)", "Systemic banking crisis start", {}),
    "DEF.MILEX_GDP": (D_MACRO, "Defence and military (SIPRI)", "Military expenditure", {}),
    "DEF.MILEX_USD": (D_MACRO, "Defence and military (SIPRI)", "Military expenditure", {}),
    "DEF.MILEX_GOV": (D_MACRO, "Defence and military (SIPRI)", "Military expenditure", {}),
    "DEF.FORCES": (D_MACRO, "Defence and military (SIPRI)", "Armed forces", {}),
    "DEF.FORCES_LF": (D_MACRO, "Defence and military (SIPRI)", "Armed forces", {}),
    "DEF.ARMS_EXP": (D_MACRO, "Defence and military (SIPRI)", "Arms transfers", {}),
    "DEF.ARMS_IMP": (D_MACRO, "Defence and military (SIPRI)", "Arms transfers", {}),
    "FIN.CREDIT_GAP": (D_RATES, "Credit cycle (BIS)", "Credit-to-GDP gap", {}),
    "FIN.CREDIT_NF_GDP": (D_RATES, "Credit by borrower (BIS total credit)", "Non-financial sector, % of GDP", {}),
    "FIN.CREDIT_HH_GDP": (D_RATES, "Credit by borrower (BIS total credit)", "Households, % of GDP", {}),
    "FIN.CREDIT_NFC_GDP": (D_RATES, "Credit by borrower (BIS total credit)", "Non-financial corporations, % of GDP", {}),
    "FIN.CREDIT_GOV_GDP": (D_RATES, "Credit by borrower (BIS total credit)", "General government, % of GDP", {"gov_level": "General government"}),
    "FIN.CREDIT_BANK_GDP": (D_RATES, "Credit by borrower (BIS total credit)", "Bank credit to private sector, % of GDP", {}),
    "FIN.USD_CREDIT": (D_RATES, "Foreign-currency credit (BIS global liquidity)", "US dollar credit to non-banks, level", {}),
    "FIN.USD_CREDIT_YOY": (D_RATES, "Foreign-currency credit (BIS global liquidity)", "US dollar credit to non-banks, growth", {}),
    "CB.ASSETS_GDP": (D_RATES, "Central bank balance sheet (BIS)", "Total assets, % of GDP", {}),
    "CB.ASSETS": (D_RATES, "Central bank balance sheet (BIS)", "Total assets, national currency", {}),
    "CPI.M_INDEX": (D_MACRO, "Prices", "Consumer prices, monthly index (BIS long series)", {}),
    "IMF.CPI": (D_MACRO, "Prices", "Consumer prices, monthly index (IMF)", {}),
    "IMF.CPI_YOY": (D_MACRO, "Prices", "Consumer inflation, monthly year on year (IMF)", {}),
    "IMF.CPI_CP01": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Food and non-alcoholic beverages", {}),
    "IMF.CPI_CP02": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Alcoholic beverages and tobacco", {}),
    "IMF.CPI_CP03": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Clothing and footwear", {}),
    "IMF.CPI_CP04": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Housing, water, electricity, gas, fuels", {}),
    "IMF.CPI_CP05": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Furnishings and household equipment", {}),
    "IMF.CPI_CP06": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Health", {}),
    "IMF.CPI_CP07": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Transport", {}),
    "IMF.CPI_CP08": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Communication", {}),
    "IMF.CPI_CP09": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Recreation and culture", {}),
    "IMF.CPI_CP10": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Education", {}),
    "IMF.CPI_CP11": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Restaurants and hotels", {}),
    "IMF.CPI_CP12": (D_MACRO, "Consumer prices by division (IMF, COICOP)", "Miscellaneous goods and services", {}),
    "IMF.PPI": (D_MACRO, "Prices", "Producer prices (IMF)", {}),
    "IMF.WPI": (D_MACRO, "Prices", "Wholesale prices (IMF)", {}),
    "IMF.IP": (D_MACRO, "Activity", "Industrial production (IMF)", {}),
    "IMF.IP_SA": (D_MACRO, "Activity", "Industrial production, seasonally adjusted (IMF)", {}),
    "IMF.IP_MFG": (D_MACRO, "Activity", "Manufacturing production (IMF)", {}),
    "IMF.GDP_REAL_SA": (D_MACRO, "Activity", "Real GDP, quarterly, seasonally adjusted (IMF)", {}),
    "IMF.GDP_REAL_NSA": (D_MACRO, "Activity", "Real GDP, quarterly, not seasonally adjusted (IMF)", {}),
    "IMF.GDP_NOM": (D_MACRO, "Activity", "Nominal GDP, quarterly (IMF)", {}),
    "IMF.UNEMP": (D_MACRO, "Labour", "Unemployment rate, monthly (IMF)", {}),
    "IMF.UNEMP_Q": (D_MACRO, "Labour", "Unemployment rate, quarterly (IMF)", {}),
    "IMF.RESERVES": (D_MACRO, "External sector", "Total reserves incl. gold, USD (IMF)", {}),
    "IMF.RESERVES_XGOLD": (D_MACRO, "External sector", "Reserves excl. gold, USD (IMF)", {}),
    "IMF.EXPORTS_G": (D_MACRO, "External sector", "Goods exports, monthly, USD (IMF)", {}),
    "IMF.IMPORTS_G": (D_MACRO, "External sector", "Goods imports, monthly, USD (IMF)", {}),
    "IMF.MONEY_BROAD": (D_RATES, "Money (IMF)", "Broad money", {}),
    "IMF.MONEY_BASE": (D_RATES, "Money (IMF)", "Base money", {}),
    "IMF.RATE_POLICY": (D_RATES, "Short-term rates", "Central bank policy rate (IMF)", {}),
    "IMF.RATE_DISCOUNT": (D_RATES, "Short-term rates", "Discount rate (IMF)", {}),
    "IMF.RATE_MM": (D_RATES, "Short-term rates", "Money market rate (IMF)", {}),
    "IMF.RATE_IB3M": (D_RATES, "Short-term rates", "3-month interbank rate (IMF)", {}),
    "IMF.RATE_TBILL": (D_RATES, "Short-term rates", "Treasury bill yield (IMF)", {}),
    "IMF.RATE_LENDING": (D_RATES, "Bank rates (IMF)", "Lending rate", {}),
    "IMF.RATE_DEPOSIT": (D_RATES, "Bank rates (IMF)", "Deposit rate", {}),
    "IMF.YLD_GOVT": (D_RATES, "Government bond yields", "National benchmark (IMF)", {}),
    "CPI.M_YOY": (D_MACRO, "Prices", "Consumer inflation, monthly year on year (BIS long series)", {}),
    "FIN.CREDIT_GDP": (D_RATES, "Credit cycle (BIS)", "Private credit, % of GDP", {}),
    "FIN.DSR": (D_RATES, "Credit cycle (BIS)", "Debt service ratio, private sector", {}),
    "FIN.DSR_HH": (D_RATES, "Credit cycle (BIS)", "Debt service ratio, households", {}),
}
INSTRUMENT = {  # kind -> instrument facet
    "price_index": "Index (price)", "total_return_index": "Index (total return)",
    "etf_total_return": "ETF (total return)", "etf_price": "ETF (price)", "fx_rate": "Exchange rate",
    "commodity_price": "Commodity price", "rate_pct": "Interest rate", "yield_pct": "Bond yield",
    "spread_pp": "Spread (derived)", "governance_score": "Composite indicator", "uncertainty_index": "Text-based index",
    "geo_indicator": "Official statistic", "macro_indicator": "Official statistic",
    "volatility_index": "Index (implied volatility)", "eer_index": "Index (effective exchange rate)",
    "alt_indicator": "Alternative data estimate",
}
OPEN_LICENCE = {"bis", "bisxru", "bisbulk", "uncertainty", "oecd", "ecb", "worldbank", "wbincome", "imf", "imfsdmx",
                "mof_jp", "boc", "bcb", "epu", "pinksheet"}


@lru_cache(maxsize=None)
def regions() -> dict[str, dict]:
    from .universe import economies, markets  # top-50 markets carry their UN M49 region in config/universe.toml
    out = tomllib.loads((CONFIG / "regions.toml").read_text())
    for m in markets():
        out.setdefault(m["iso3"], {"region": m["region"], "sub_region": m["sub_region"]})
    for e in economies():  # macro tier: UN M49 region from config/economies.toml
        out.setdefault(e["iso3"], {"region": e["region"], "sub_region": e["sub_region"]})
    return out


AGGREGATES = {"WLD", "EMU"}  # regions.toml: world and euro-area aggregates, not economies


@lru_cache(maxsize=None)
def economy_facts() -> dict[str, dict]:
    """Coverage tier and World Bank income group per ISO3, for the viewer's filters."""
    from .universe import economies, markets
    # IND carries the reference flag (its rows are always fetched) but is a market; only WLD and EMU are aggregates
    gift = {c["iso3"] for c in tomllib.loads((CONFIG / "countries.toml").read_text())["country"]} - AGGREGATES
    top = {m["iso3"] for m in markets()}
    out = {}
    for e in economies():
        out[e["iso3"]] = {"income": e["income"] or "Not classified"}
    for x in gift | top | set(out) | AGGREGATES:
        tier = ("Reference / aggregate" if x in AGGREGATES else "Stock market (top 50)" if x in gift or x in top
                else "Macro only (all economies)")
        out.setdefault(x, {"income": "Not classified by the World Bank"})["coverage"] = tier
    return out


def stage_of(layer: str) -> int:
    return next(k for k, (_, layers) in STAGES.items() if layer in layers)


LEGACY_EURO = {"DEM", "FRF", "ITL", "NLG", "IEP", "ESP", "BEF", "ATS", "GRD", "LUF", "FIM",
               "PTE", "SKK", "SIT", "EEK", "LVL", "LTL", "HRK", "CYP", "MTL"}  # macro tier (universe.EURO_LEGACY)


def _currency_group(ccy: str) -> str:
    if ccy in LEGACY_EURO:
        return "Legacy euro-area currency (euro from 1999)"
    if ccy in USD_PEGS:
        return "Pegged to USD"
    return "G10" if ccy in G10 else "Non-G10, floating or managed"


def classify_series(s: Series) -> dict:
    suffix = s.code.split(".", 1)[1]
    extra: dict = {}
    if s.layer == "indices_broad" or suffix == "IDX.HSCEI":
        dom, cat, sub = D_EQ, "Broad market index", BROAD[suffix]
    elif s.layer == "indices_sector":
        sector, detail = SECTOR[suffix]
        dom, cat, sub = D_EQ, "Sector", sector
        extra = {"sector": sector, "industry_detail": detail, "native_scheme": SECTOR_SCHEME[s.country_iso3]}
    elif s.layer in ("fx", "fx_official", "fx_bis", "fx_bis_monthly"):
        pair = suffix.split(".", 1)[1]
        others = [c for c in (pair[:3], pair[3:6]) if c not in ("USD", "EUR")]
        ccy = others[0] if others else pair[:3]  # USDEUR (ECB) and EURUSD (Yahoo) have no third currency
        dom = D_FX
        cat = {"fx": "Market spot rate vs USD (Yahoo)", "fx_official": "Official reference rate vs EUR (ECB)",
               "fx_bis": "Official rate vs USD, daily (BIS)",
               "fx_bis_monthly": "Official rate vs USD, monthly average (BIS)"}[s.layer]
        sub = _currency_group(ccy)
        extra = {"currency_code": ccy}
    elif s.layer in ("commodities", "commodities_monthly"):
        dom = D_CMD
        cat, sub = COMMODITY[suffix.split(".", 1)[1]]
        extra = {"pricing": "Front-month future, daily" if s.layer == "commodities"
                 else "Benchmark price, monthly (World Bank Pink Sheet)"}
    elif suffix.startswith("AIS."):
        dom, cat = D_MACRO, "Trade, ship tracking (IMF PortWatch)"
        sub = "Chokepoint transits" if suffix.startswith("AIS.CHOKE.") else {
            "AIS.PORTCALLS": "Port calls", "AIS.IMPORT": "Seaborne imports", "AIS.EXPORT": "Seaborne exports"}[suffix]
    else:
        dom, cat, sub, extra = FIXED[suffix]
        extra = dict(extra)
    reg = regions().get(s.country_iso3, {})
    return {
        "stage": stage_of(s.layer), "domain": dom, "category": cat, "subcategory": sub,
        "instrument": INSTRUMENT[s.kind],
        "region": reg.get("region", "Unassigned"), "sub_region": reg.get("sub_region", "Unassigned"),
        "coverage": economy_facts().get(s.country_iso3, {}).get("coverage", "Reference / aggregate"),
        "income": economy_facts().get(s.country_iso3, {}).get("income", "Not classified by the World Bank"),
        "licence_class": "Open data (attribution)" if s.source in OPEN_LICENCE
        else "Derived" if s.source == "derived"
        else "Publisher terms (Cboe; no redistribution)" if s.source == "cboe"
        else "Open data (non-commercial, CC BY-NC-SA)" if s.source == "jst"
        else "Publisher terms (IMF PortWatch)" if s.source == "portwatch"
        else "Publisher terms (exchange / central bank; not verified)" if s.source in ("exchidx", "cbn")
        else "Personal use only (Yahoo)" if s.source == "yahoo"
        else "Publisher terms (not classified)",
        **extra,
    }


def table(series: list[Series]) -> dict[str, dict]:
    return {s.code: classify_series(s) for s in series}
