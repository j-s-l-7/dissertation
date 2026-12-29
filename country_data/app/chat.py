"""Ask a question (the viewer's chat): Claude answers questions about the stored data by calling read-only tools.

The loop runs here, on the Messages API, so the data files and the conversation stay on this laptop. What leaves
it is the question and the tool results Claude reads, sent to Anthropic's API. No tool can read a path, run code
or reach the network: each one wraps a class the viewer API already uses, with bounded output.

Key: ANTHROPIC_API_KEY, or `anthropic_api_key = "..."` in config/local.toml (git-ignored). With only an OpenAI key
(OPENAI_API_KEY or `openai_api_key`) the same loop runs on OpenAI's API instead (openai_chat.py). Without either the
chat endpoint answers with a short "key not set" message instead of failing.
"""
from __future__ import annotations

import json
import math
import os
import time
import tomllib
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Iterator

import numpy as np
import pandas as pd
from country_data.core import paths

MODEL = "claude-opus-5-5"
EFFORT = "medium"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 32000
MAX_ROUNDS = 12            # tool rounds per question
MAX_RESULT_CHARS = 24000   # one tool result, as JSON
MAX_SESSIONS = 50
CONFIG = paths.LOCAL_SETTINGS

SYSTEM = """You answer questions about a local research database through the tools below. The database holds:
- Country series (stages 1-8): equity indices, FX, sector indices, commodities, policy rates, bond yields and
  spreads, political and governance indicators, geography, macroeconomy and demographics, for about 28 markets.
  Codes look like USA.IDX.SPX or IND.FXB.USDINR.
- Company data (stage 9) for 25 equity markets: about 38,000 companies with daily prices, return/risk/liquidity
  statistics, sector and size, and data-quality flags. Symbols are Yahoo symbols (7203.T, PETR4.SA); delisted
  companies added from exchange files use <ISO3>:<code> (CHN:sh.600001, TWN:2318, BRA:ABCB3).
- Market x sector monthly equal-weight and median returns, built bottom-up from primary common stock, with
  "All sectors (incl. delisted)" for China and Taiwan next to "All sectors (listed today)".
- Monthly price-based characteristics per company (momentum, reversal, volatility, beta, idiosyncratic volatility,
  52-week high, max return, Amihud illiquidity, Corwin-Schultz and Abdi-Ranaldo spreads) and country long-short
  decile returns for several signals. No historical size/value/turnover: there are no point-in-time share counts.
- US "consistent compounder" screen from SEC figures: 5-year mean and minimum ROE, revenue growth vs the nominal
  GDP hurdle, growth volatility (facet compounder; thresholds are this store's).
- US only: SEC annual financials (as first filed), insider open-market trades (Forms 3/4/5, 2006+), earnings
  release dates from 8-K Item 2.02 with before-open/after-close timing, the release texts themselves (being
  downloaded), FINRA daily short-sale volume (2018+).
- A country scorecard per year in the format of the published "10 rules" for breakout nations (growth, people,
  political cycle, state, geography/trade, factories, inflation, currency, debt, hype; billionaires has no free
  data), with each rule's backtest against later equity returns. Thresholds are this store's, not any firm's.
- Country series also include BIS credit-to-GDP gaps and debt service ratios (quarterly), World Uncertainty Index,
  Geopolitical Risk and Trade Policy Uncertainty, and Cboe implied volatility indices (VIX from 1990).

How to answer:
- Every number you state must come from a tool result in this conversation, with its date or period. Do not
  fill gaps from memory. If the data does not hold the answer, say so and say what it does hold.
- Pass on the caveats the tools report: survivorship (Yahoo lists today's companies; delisted companies exist
  only for China, Taiwan and Brazil, and Brazil's are unadjusted), quality flags, unadjusted prices, missing INR
  conversion, look-ahead rules (no market-cap weights in history; SEC figures dated by filing).
- Keep answers short. Use a small markdown table when comparing several items. Name the series codes or
  symbols you used so the user can open them in the viewer.
- This is a data assistant: describe what the data shows; do not give investment advice."""


# ---------------------------------------------------------------- input validation (eager streaming skips it)

def validate(schema: dict, value: Any, path: str = "input") -> str | None:
    """A small JSON-schema check for the tool schemas below: type, enum, required, bounds, nested items."""
    t = schema.get("type")
    checks = {"string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
              "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
              "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
              "array": lambda v: isinstance(v, list), "object": lambda v: isinstance(v, dict),
              "null": lambda v: v is None}
    if isinstance(t, list):  # e.g. ["number", "null"]
        if not any(checks[x](value) for x in t):
            return f"{path} should be one of {t}"
        if value is None:
            return None
        t = next(x for x in t if checks[x](value))
    if t and not checks[t](value):
        return f"{path} should be {t}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{path} should be one of {schema['enum']}"
    if t in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            return f"{path} should be >= {schema['minimum']}"
        if "maximum" in schema and value > schema["maximum"]:
            return f"{path} should be <= {schema['maximum']}"
    if t == "array":
        if len(value) > schema.get("maxItems", 1000):
            return f"{path} has more than {schema['maxItems']} items"
        for i, v in enumerate(value):
            err = validate(schema.get("items", {}), v, f"{path}[{i}]")
            if err:
                return err
    if t == "object":
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                return f"{path}.{k} is required"
        for k, v in value.items():
            if k not in props:
                if schema.get("additionalProperties") is False:
                    return f"{path}.{k} is not a known field"
                continue
            err = validate(props[k], v, f"{path}.{k}")
            if err:
                return err
    return None


def _clean(x: Any) -> Any:
    """JSON-safe: NaN/inf -> None, numpy and pandas scalars -> Python, dates -> ISO text."""
    if x is None or x is pd.NA or x is pd.NaT:
        return None
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, float):
        return None if math.isnan(x) or math.isinf(x) else round(x, 6)
    if hasattr(x, "item") and not isinstance(x, (str, bytes)):
        try:
            return _clean(x.item())
        except (ValueError, AttributeError):
            pass
    if not isinstance(x, str) and hasattr(x, "isoformat"):
        return x.isoformat()[:10]
    return x


def _thin(points: list, n: int) -> list:
    """At most n points, evenly spaced, always keeping the last."""
    if len(points) <= n:
        return points
    step = len(points) / n
    out = [points[int(i * step)] for i in range(n - 1)]
    return out + [points[-1]]


# ---------------------------------------------------------------- tools

FACET_FIELDS = ["iso3", "status", "exchange", "sector", "industry", "security_type", "listing_type", "size",
                "quality", "source", "compounder", "roe_check"]
SCREEN_COLUMNS = ["symbol", "name", "iso3", "status", "exit_date", "sector", "industry", "size", "market_cap_usd",
                  "ret_1y", "ret_5y", "ret_full_ann", "vol_1y", "max_drawdown", "div_yield_ttm",
                  "traded_value_3m_usd", "mom_12_1", "beta_36m", "spread_ar_12m", "char_month", "insider_net_6m",
                  "short_ratio_3m", "roe_5y", "roe_min_5y", "rev_cagr_5y", "compounder", "roe_check", "first_date", "last_date",
                  "quality", "source"]
FIN_METRICS = ["revenue", "gross_profit", "operating_income", "net_income", "eps_diluted", "operating_cash_flow",
               "capex", "dividends_paid", "rnd", "total_assets", "total_liabilities", "equity", "cash",
               "long_term_debt"]
RANGE_METRICS = ["market_cap_usd", "ret_1y", "ret_3y", "ret_5y", "ret_10y", "ret_full_ann", "vol_1y", "vol_5y",
                 "max_drawdown", "traded_value_3m_usd", "div_yield_ttm", "n_days", "first_year", "mom_12_1",
                 "mom_6_1", "beta_36m", "ivol_36m", "high52", "max_ret_1m", "amihud_3m", "spread_ar_12m",
                 "spread_cs_12m", "zero_ret_3m", "insider_net_6m", "insider_buys_6m", "short_ratio_3m", "roe_5y",
                 "roe_min_5y", "rev_cagr_5y", "ni_cagr_5y", "growth_vol_5y"]
_str = {"type": "string"}
_strs = {"type": "array", "items": _str, "maxItems": 40}

TOOL_SPECS: list[dict] = [
    {"name": "search_series",
     "description": "Find country series (stages 1-8) by words in the name, code, layer or category, optionally "
                    "for one country (ISO3) or domain. Returns codes with unit, frequency, coverage and source. "
                    "Use it before get_series when you do not know the exact code.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["query"], "properties": {
         "query": {"type": "string", "description": "Words to match, e.g. 'policy rate', '10y yield', 'GDP'."},
         "country": {"type": "string", "description": "ISO3 code, e.g. JPN. Optional."},
         "domain": {"type": "string", "enum": ["Commodities", "Currencies", "Equity markets", "Geography",
                                               "Interest rates and credit", "Macroeconomy",
                                               "Politics and governance"]},
         "limit": {"type": "integer", "minimum": 1, "maximum": 40}}}},
    {"name": "get_series",
     "description": "Observations of one country series, resampled to at most max_points (last value per period), "
                    "with first/last/min/max. inr=true converts money series to INR with the FX known on each "
                    "date. Dates are ISO.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["code"], "properties": {
         "code": {"type": "string"}, "start": {"type": "string", "description": "YYYY-MM-DD"},
         "end": {"type": "string", "description": "YYYY-MM-DD"}, "inr": {"type": "boolean"},
         "frequency": {"type": "string", "enum": ["native", "monthly", "quarterly", "annual"]},
         "max_points": {"type": "integer", "minimum": 5, "maximum": 300}}}},
    {"name": "screen_companies",
     "description": "Filter, sort and list companies (stage 9). Filters are lists of exact facet values (see "
                    "count_by to discover values). ranges bounds numeric fields: returns and volatility are "
                    "fractions (0.1 = 10%), market cap and traded value in USD. Returns up to 50 rows plus the "
                    "total match count; count_by adds counts per value of one facet under the same filters. "
                    "Delisted companies have blank trailing returns (ret_1y..ret_10y).",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {
         "filters": {"type": "object", "additionalProperties": False,
                     "properties": {f: _strs for f in FACET_FIELDS}},
         "query": {"type": "string", "description": "Text in the symbol or name."},
         "ranges": {"type": "object", "additionalProperties": False,
                    "properties": {m: {"type": "array", "items": {"type": ["number", "null"]}, "maxItems": 2}
                                   for m in RANGE_METRICS}},
         "sort": {"type": "string", "enum": RANGE_METRICS + ["name", "symbol", "last_date", "first_date"]},
         "descending": {"type": "boolean"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 50},
         "count_by": {"type": "string", "enum": FACET_FIELDS}}}},
    {"name": "company_detail",
     "description": "Everything stored about one company: classification, status and exit date, data source and "
                    "adjustment, statistics and quality flags, and for US-listed companies the latest SEC "
                    "annual figures.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["symbol"],
                      "properties": {"symbol": _str}}},
    {"name": "company_prices",
     "description": "Month-end adjusted close (dividends and splits) of one company and the return per month or "
                    "calendar year, in its own currency or INR.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["symbol"], "properties": {
         "symbol": _str, "inr": {"type": "boolean"}, "start": _str, "end": _str,
         "frequency": {"type": "string", "enum": ["monthly", "annual"]}}}},
    {"name": "sec_financials",
     "description": "Annual SEC financial figures for a US-listed company by ticker (as first filed; `filed` is "
                    "when each number became public).",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["ticker"], "properties": {
         "ticker": _str, "metrics": {"type": "array", "items": {"type": "string", "enum": FIN_METRICS},
                                     "maxItems": 14},
         "years": {"type": "integer", "minimum": 1, "maximum": 18}}}},
    {"name": "market_returns",
     "description": "Trailing returns per market x sector (compounded, annualised beyond 1 year) from monthly "
                    "equal-weight ('ew') or median returns of primary common stock without quality flags. 'median' "
                    "compounds each month's cross-company median: it is NOT the return of the median company over "
                    "the window and runs well below equal weight over long windows; describe it that way. Sector "
                    "'All sectors (incl. delisted)' exists only where delisted companies were added (China, Taiwan); "
                    "compare it with 'All sectors (listed today)' for the survivorship gap. Cells with fewer than 5 "
                    "companies are left out.",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {
         "window": {"type": "string", "enum": ["1y", "3y", "5y", "10y"]},
         "stat": {"type": "string", "enum": ["median", "ew"]}, "ccy": {"type": "string", "enum": ["inr", "local"]},
         "countries": _strs, "sectors": _strs}}},
    {"name": "market_index",
     "description": "Monthly bottom-up index (rebased to 100) for one market x sector, with calendar-year returns "
                    "and the company count. Use sector 'All sectors (listed today)' for the whole market, or 'All "
                    "sectors (incl. delisted)' for China and Taiwan. With stat 'median' the index compounds each "
                    "month's cross-company median, not the median company's return.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["iso3", "sector"],
                      "properties": {"iso3": _str, "sector": _str,
                                     "stat": {"type": "string", "enum": ["median", "ew"]},
                                     "ccy": {"type": "string", "enum": ["inr", "local"]}}}},
    {"name": "company_characteristics",
     "description": "Monthly price-based characteristics of one company (each row uses prices up to that month's "
                    "end only): ret_1m, mom_12_1, mom_6_1, vol_3m, max_ret_1m, skew_12m, high52, zero_ret_3m, "
                    "amihud_3m (|return| per USD million traded), spread_cs/ar (fractions), beta_36m, ivol_36m.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["symbol"], "properties": {
         "symbol": _str, "start": _str, "end": _str,
         "columns": {"type": "array", "items": _str, "maxItems": 15}}}},
    {"name": "us_company_events",
     "description": "For a US ticker: earnings release dates from 8-K Item 2.02 (timing before open / during / after "
                    "close, and the first trading day the market could react), monthly insider open-market buys "
                    "and sells by filing month, and FINRA monthly short-sale share of reported volume.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["ticker"], "properties": {
         "ticker": _str, "months": {"type": "integer", "minimum": 1, "maximum": 120}}}},
    {"name": "signal_returns",
     "description": "Monthly returns of an equal-weight top-minus-bottom decile portfolio formed at each month end on "
                    "a characteristic, per market (primary common stock, no quality flags, adjusted prices, >= 50 "
                    "stocks). Signals: mom_12_1, rev (1-month reversal, sign flipped), vol_3m (low minus high), "
                    "beta_36m (low minus high), amihud_3m (illiquid minus liquid), high52. Returns summary statistics "
                    "and, for US momentum, the correlation with Ken French's UMD factor.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["signal"], "properties": {
         "signal": {"type": "string", "enum": ["mom_12_1", "rev", "vol_3m", "beta_36m", "amihud_3m", "high52"]},
         "countries": _strs, "start": _str}}},
    {"name": "country_scorecard",
     "description": "Country scorecard for one year: per rule the raw value and a +1/0/-1 score, the total, and the "
                    "equity index return in INR over the next 1/3/5 years where already known; plus the backtest of "
                    "each rule (mean rank correlation with later returns, t-stats with and without the overlap "
                    "adjustment). Year t is scored as of 30 June of t+1.",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {
         "year": {"type": "integer", "minimum": 1995, "maximum": 2100}, "countries": _strs,
         "include_backtest": {"type": "boolean"}}}},
    {"name": "country_pair_history",
     "description": "Year-by-year record between two countries, for empirical game theory from history (who allied "
                    "with, fought, voted with, traded with whom): alliances (ATOP 1815-2018, COW 1816-2012), "
                    "militarised disputes (COW MIDs 1816-2014: onsets, highest hostility 1-5, fatality level), "
                    "interstate armed conflict (UCDP 1946-2025: 1 = 25-999 battle deaths, 2 = war), "
                    "UN General Assembly ideal-point distance (1946-2025), diplomatic representation (1817-2005), "
                    "defence cooperation agreements (1980-2010), trade flows a->b and b->a in thousand USD, trade "
                    "agreements, WTO/EU membership (CEPII Gravity 1948-2021, IMF annual sums after); monthly trade both "
                    "ways for the last 3 years with year-on-year change (IMF, to the latest month); portfolio holdings of "
                    "each other's securities (IMF PIP/CPIS 1997-2025) and direct investment positions (IMF DIP/CDIS "
                    "2009-2024), and bank claims of each side's banks on the other (BIS consolidated banking statistics, "
                    "year-end, from 1983), plus cross-border claims and liabilities of banks located in each country on residents "
                    "of the other (BIS locational banking statistics, year-end, from 1977; e.g. deposits from one country "
                    "held in the other's banks); plus each side's military capabilities "
                    "(COW NMC v7: military spending, personnel, CINC; 1816-2022). Actors: the store's economies plus "
                    "RUS UKR IRN PAK TUR PRK POL ARG EGY NGA QAT. Also returns tit-for-tat summaries: how often a "
                    "dispute year was followed by another, and how trade and UN-vote distance moved after disputes.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["a", "b"], "properties": {
         "a": _str, "b": _str, "start": {"type": "integer", "minimum": 1815, "maximum": 2100},
         "end": {"type": "integer", "minimum": 1815, "maximum": 2100}}}},
    {"name": "market_regimes",
     "description": "Stochastic and regime models of each country's benchmark index (local currency): GARCH(1,1) and "
                    "GJR-GARCH with Student-t errors (persistence, half-life of volatility shocks, long-run and latest "
                    "conditional volatility, leverage asymmetry), Hill tail index of daily returns (about 3 = fat "
                    "tails), and a two-regime Markov-switching model of monthly returns (regime means and "
                    "volatilities, expected durations, the filtered probability of the high-volatility regime by "
                    "month). Parameters use each full sample; filtered probabilities use returns up to each month.",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {
         "countries": _strs, "history_months": {"type": "integer", "minimum": 0, "maximum": 600}}}},
    {"name": "earnings_release",
     "description": "Text of a US company's most recent earnings releases as filed with the SEC (8-K Item 2.02/12 "
                    "exhibits: press release, often CFO commentary or prepared remarks), with acceptance time and "
                    "whether it came before the open or after the close. Only filings already downloaded are "
                    "available (the backfill is running). Transcripts of calls are not collected.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["ticker"], "properties": {
         "ticker": _str, "n": {"type": "integer", "minimum": 1, "maximum": 3},
         "max_chars": {"type": "integer", "minimum": 2000, "maximum": 20000}}}},
    {"name": "related_data",
     "description": "Data linked to one item, for reading it in the broader picture: for a series, the same "
                    "country's key indicators, the same indicator in other countries, and correlations; for a company, "
                    "its country card, same-industry peers, sector index and return correlations; for a country, its "
                    "card next to every other country's card and global drivers.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["kind", "id"], "properties": {
         "kind": {"type": "string", "enum": ["series", "company", "country"]}, "id": _str}}},
    {"name": "correlations",
     "description": "Pairwise correlations of monthly data for up to 12 items: series codes, or companies written "
                    "EQ:<symbol>. transform 'change' (default) uses % changes for positive series and differences "
                    "otherwise; 'level' uses levels. At least 24 overlapping months. Correlation is association only.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["items"], "properties": {
         "items": {"type": "array", "items": _str, "maxItems": 12}, "start": _str,
         "transform": {"type": "string", "enum": ["change", "level"]}}}},
    {"name": "country_card",
     "description": "One country's latest key readings in one place: equity index returns (local and INR), currency "
                    "vs USD, policy rate, 10y yield, inflation, growth, credit gap, debt service, REER vs its 10-year "
                    "mean, uncertainty, geopolitical risk, port calls, and the scorecard total and rules.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["iso3"],
                      "properties": {"iso3": _str}}},
    {"name": "data_coverage",
     "description": "Coverage per equity market (listed, primary common, with prices, earliest date, delisted "
                    "companies, US exits without prices) and the latest verification checks.",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {}}},
]


class Tools:
    """The read-only tools, over the viewer API's own data objects (passed in, so nothing is loaded twice)."""

    def __init__(self, data: Callable, companies: Callable, markets: Callable, financials: Callable, root: Path):
        self.data, self.companies, self.markets, self.financials = data, companies, markets, financials
        self.root = Path(root)
        self.specs = {t["name"]: t for t in TOOL_SPECS}
        self._tax = None

    def definitions(self) -> list[dict]:
        return [{**t, "eager_input_streaming": True} for t in TOOL_SPECS]

    def run(self, name: str, args: dict) -> tuple[bool, str]:
        """(ok, JSON text). Bad input and missing data come back as an error result, never an exception."""
        spec = self.specs.get(name)
        if spec is None:
            return False, json.dumps({"error": f"unknown tool {name}"})
        err = validate(spec["input_schema"], args)
        if err:
            return False, json.dumps({"error": f"invalid input: {err}"})
        try:
            out = getattr(self, name)(**args)
        except LookupError as e:
            return False, json.dumps({"error": str(e)})
        except Exception as e:  # a tool bug must not end the conversation: report it as the tool's result
            return False, json.dumps({"error": f"tool failed: {type(e).__name__}: {str(e)[:200]}"})
        text = json.dumps(_clean(out), ensure_ascii=False, separators=(",", ":"))
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + '... [truncated: narrow the request]'
        return True, text

    # -- series
    def search_series(self, query: str, country: str | None = None, domain: str | None = None, limit: int = 20):
        from country_data.core import taxonomy
        d = self.data()
        if self._tax is None:
            self._tax = taxonomy.table(list(d.catalogue.values()))
        m = d.meta.copy()
        if country:
            m = m[m["country_iso3"] == country.upper()]
        tax = pd.DataFrame.from_dict(self._tax, orient="index")
        m = m.join(tax[["domain", "category", "subcategory"]], on="code")
        if domain:
            m = m[m["domain"] == domain]
        hay = (m["code"] + " " + m["name"] + " " + m["layer"] + " " + m["category"].fillna("") + " "
               + m["subcategory"].fillna("")).str.lower()
        words = [w for w in query.lower().split() if w]
        score = sum(hay.str.contains(w, regex=False).astype(int) for w in words) if words else 0
        m = m.assign(_score=score)
        m = m[m["_score"] > 0] if words else m
        m = m.sort_values(["_score", "n_obs"], ascending=False).head(limit)
        cols = ["code", "name", "country_iso3", "unit", "freq", "first_date", "last_date", "n_obs", "source",
                "domain", "category"]
        return {"matches": m[cols].to_dict("records"), "shown": len(m)}

    def get_series(self, code: str, start: str | None = None, end: str | None = None, inr: bool = False,
                   frequency: str = "native", max_points: int = 120):
        d = self.data()
        if code not in d.codes:
            raise LookupError(f"no series {code}: use search_series")
        s, unit = d.values(code, inr)
        s = s.dropna().sort_index()
        if start:
            s = s[s.index >= pd.Timestamp(start)]
        if end:
            s = s[s.index <= pd.Timestamp(end)]
        rule = {"monthly": "ME", "quarterly": "QE", "annual": "YE"}.get(frequency)
        if rule and len(s):
            s = s.resample(rule).last().dropna()
        spec = d.catalogue[code]
        pts = [[i.date().isoformat(), float(v)] for i, v in s.items()]
        return {"code": code, "name": spec.name, "unit": unit, "frequency": frequency if rule else spec.freq,
                "n": len(pts), "first": pts[0] if pts else None, "last": pts[-1] if pts else None,
                "min": float(s.min()) if len(s) else None, "max": float(s.max()) if len(s) else None,
                "values": _thin(pts, max_points), "source": spec.source}

    # -- companies
    def screen_companies(self, filters: dict | None = None, query: str = "", ranges: dict | None = None,
                         sort: str = "market_cap_usd", descending: bool = True, limit: int = 20,
                         count_by: str | None = None):
        c = self.companies()
        f = {k: v for k, v in (filters or {}).items() if v}
        r = {k: ((v[0] if len(v) > 0 else None), (v[1] if len(v) > 1 else None)) for k, v in (ranges or {}).items()}
        page = c.page(f, query, sort, descending, limit, 0, r)
        rows = [{k: row.get(k) for k in SCREEN_COLUMNS} for row in page["rows"]]
        out = {"total_matching": page["total"], "rows": rows,
               "note": "ret_* and vol are fractions; trailing returns end at each company's last price date."}
        if count_by:
            out["counts_by_" + count_by] = c.facets(f, query, r)[count_by][:60]
        return out

    def company_detail(self, symbol: str):
        c = self.companies()
        if c.by_symbol is None or symbol not in c.by_symbol.index:
            raise LookupError(f"no company {symbol}: use screen_companies with query=")
        row = c.by_symbol.loc[symbol].to_dict()
        out = {"company": row}
        if row.get("iso3") == "USA":
            fin = self.financials().annual(symbol, years=5)
            if fin:
                out["sec_annual"] = fin
        return out

    def company_prices(self, symbol: str, inr: bool = False, start: str | None = None, end: str | None = None,
                       frequency: str = "monthly"):
        p = self.companies().prices(symbol, self.data() if inr else None)
        if p is None:
            raise LookupError(f"no prices stored for {symbol}")
        s = pd.Series(p["adj_close"], index=pd.to_datetime(p["dates"])).sort_index()
        if start:
            s = s[s.index >= pd.Timestamp(start)]
        if end:
            s = s[s.index <= pd.Timestamp(end)]
        m = s.resample("YE" if frequency == "annual" else "ME").last().dropna()
        ret = m.pct_change()
        pts = [[i.date().isoformat(), float(v), None if pd.isna(r) else float(r)] for (i, v), r in zip(m.items(), ret)]
        return {"symbol": symbol, "name": p["name"], "unit": p["unit"], "columns": ["period_end", "adj_close", "return"],
                "values": _thin(pts, 240), "first_date": p["dates"][0] if p["dates"] else None,
                "last_date": p["dates"][-1] if p["dates"] else None}

    def sec_financials(self, ticker: str, metrics: list[str] | None = None, years: int = 8):
        out = self.financials().annual(ticker.upper(), metrics, years)
        if out is None:
            raise LookupError(f"no SEC filer with current ticker {ticker} (SEC lists tickers of trading companies)")
        return out

    def company_characteristics(self, symbol: str, start: str | None = None, end: str | None = None,
                                columns: list[str] | None = None):
        c = self.companies()
        if c.by_symbol is None or symbol not in c.by_symbol.index:
            raise LookupError(f"no company {symbol}")
        iso3 = c.by_symbol.loc[symbol, "iso3"]
        path = self.root / "curated" / "equity" / "characteristics" / f"{iso3}.parquet"
        if not path.exists():
            raise LookupError("characteristics not built: python -m country_data equity characteristics")
        df = pd.read_parquet(path, filters=[("symbol", "==", symbol)]).sort_values("month")
        if start:
            df = df[df["month"] >= pd.Timestamp(start)]
        if end:
            df = df[df["month"] <= pd.Timestamp(end)]
        keep = ["month", "available_from", *[x for x in (columns or []) if x in df.columns]] if columns else \
            [x for x in df.columns if x not in ("symbol", "char_version")]
        rows = df[keep].to_dict("records")
        return {"symbol": symbol, "iso3": iso3, "n_months": len(rows), "rows": _thin(rows, 120),
                "note": "Fractions (0.05 = 5%); beta vs the market's equal-weight return; a value dated month t uses "
                        "prices up to that month's last trading day."}

    def us_company_events(self, ticker: str, months: int = 24):
        usa = self.root / "curated" / "equity" / "exchange" / "USA"
        t = ticker.upper().replace(".", "-")
        out: dict = {"ticker": t}
        cik = self.financials().cik(t) if self.financials().ok else None
        out["cik"] = cik
        if cik and (usa / "sec_earnings_events.parquet").exists():
            ev = pd.read_parquet(usa / "sec_earnings_events.parquet", filters=[("cik", "==", cik)])
            out["earnings_releases"] = ev.sort_values("filed", ascending=False).head(12)[
                ["filed", "accepted_et", "timing", "event_day", "form"]].to_dict("records")
        if cik and (usa / "sec_insider_monthly.parquet").exists():
            m = pd.read_parquet(usa / "sec_insider_monthly.parquet", filters=[("issuer_cik", "==", cik)])
            out["insider_monthly"] = m.sort_values("month").tail(months)[
                ["month", "n_buys", "n_sells", "buy_value", "sell_value", "buyers", "net_purchase_ratio"]
            ].to_dict("records")
        if (usa / "finra_short_monthly.parquet").exists():
            f = pd.read_parquet(usa / "finra_short_monthly.parquet", filters=[("symbol", "==", t)])
            out["finra_short_monthly"] = f.sort_values("month").tail(min(months, 36))[
                ["month", "short_ratio", "short_volume", "total_volume"]].to_dict("records")
        if len(out) <= 2:
            raise LookupError(f"no SEC filer or FINRA data for {ticker}")
        out["note"] = ("Insider months are months of filing (when trades became public). FINRA short_ratio is the short "
                       "share of volume reported to FINRA facilities, not short interest.")
        return out

    def signal_returns(self, signal: str, countries: list[str] | None = None, start: str | None = None):
        d = self.root / "curated" / "equity"
        p = d / "characteristic_portfolios.parquet"
        if not p.exists():
            raise LookupError("portfolios not built: python -m country_data equity characteristics")
        df = pd.read_parquet(p)
        df = df[df["signal"] == signal]
        if countries:
            df = df[df["iso3"].isin([c.upper() for c in countries])]
        if start:
            df = df[pd.to_datetime(df["month"]) >= pd.Timestamp(start)]
        rows = []
        for iso3, g in df.groupby("iso3"):
            r = g["ls_ret"]
            sd = float(r.std())
            rows.append({"iso3": iso3, "months": int(len(r)), "first": str(g["month"].min())[:10],
                         "last": str(g["month"].max())[:10], "mean_monthly": float(r.mean()),
                         "ann_mean": float(r.mean() * 12), "ann_vol": sd * 12 ** 0.5,
                         "t_stat": float(r.mean() / (sd / len(r) ** 0.5)) if sd > 0 and len(r) > 1 else None,
                         "median_stocks_per_month": int(g["n"].median())})
        out = {"signal": signal, "by_market": rows,
               "note": "Equal-weight decile spread, formed at month end t, return in t+1; survivor-tilted outside "
                       "China and Taiwan. The universe excludes stocks with today's data-quality flag, which is computed "
                       "over each stock's full history, so the universe itself has some look-ahead: use these as checks "
                       "of the calculations, not as tradable backtests."}
        chk = d / "characteristic_checks.parquet"
        if signal == "mom_12_1" and chk.exists():
            out["check_vs_french_umd"] = pd.read_parquet(chk).to_dict("records")
        return out

    # -- markets
    def market_returns(self, window: str = "1y", stat: str = "median", ccy: str = "inr",
                       countries: list[str] | None = None, sectors: list[str] | None = None):
        h = self.markets().heatmap(window, stat, ccy)
        cells = [x for x in h["cells"] if (not countries or x["iso3"] in countries)
                 and (not sectors or x["sector"] in sectors)]
        return {**h, "cells": cells[:300], "unit": "fraction per year (compounded)"}

    def market_index(self, iso3: str, sector: str, stat: str = "median", ccy: str = "inr"):
        ix = self.markets().index(iso3, sector, stat, ccy)
        if not ix["dates"]:
            raise LookupError(f"no index for {iso3} x {sector}: see market_returns for available cells")
        s = pd.Series(ix["values"], index=pd.to_datetime(ix["dates"]))
        yearly = s.resample("YE").last()
        yr = (yearly / yearly.shift() - 1).dropna()
        return {"iso3": iso3, "sector": sector, "stat": stat, "ccy": ccy,
                "calendar_year_returns": {str(i.year): float(v) for i, v in yr.items()},
                "level_monthly": _thin([[d, v] for d, v in zip(ix["dates"], ix["values"])], 120),
                "companies_last_month": ix["n"][-1] if ix["n"] else None,
                "note": "Year returns use the December level; the first year is partial."}

    def country_scorecard(self, year: int | None = None, countries: list[str] | None = None,
                          include_backtest: bool = True):
        d = self.root / "curated" / "scorecard"
        if not (d / "scorecard.parquet").exists():
            raise LookupError("scorecard not built: python -m country_data scorecard")
        sc = pd.read_parquet(d / "scorecard.parquet")
        long = pd.read_parquet(d / "scorecard_long.parquet")
        y = year if year and year in set(sc["year"]) else int(sc["year"].max())
        sc, long = sc[sc["year"] == y], long[long["year"] == y]
        if countries:
            cs = [c.upper() for c in countries]
            sc, long = sc[sc["iso3"].isin(cs)], long[long["iso3"].isin(cs)]
        rules = {r: g.set_index("iso3")[["value", "score"]].to_dict("index") for r, g in long.groupby("rule")}
        out = {"year": y, "as_of": str(sc["as_of"].iat[0]) if len(sc) else None,
               "totals": sc.sort_values("total", ascending=False)[["iso3", "total", "rules_scored", "fwd_1y", "fwd_3y",
                                                                    "fwd_5y"]].to_dict("records"),
               "rules": rules,
               "note": "Scores +1 favourable / -1 unfavourable; thresholds are this store's reading of the published "
                       "rules. Forward returns: official index in INR, % a year (mostly price indices)."}
        if include_backtest and (d / "scorecard_backtest.parquet").exists():
            out["backtest"] = pd.read_parquet(d / "scorecard_backtest.parquet").to_dict("records")
        return out

    def country_pair_history(self, a: str, b: str, start: int | None = None, end: int | None = None):
        d = self.root / "curated" / "dyads"
        if not (d / "dyad_year.parquet").exists():
            raise LookupError("country-pair data not built: python -m country_data dyads build")
        a, b = a.upper(), b.upper()
        dy = pd.read_parquet(d / "dyad_year.parquet")
        ab = dy[(dy["a"] == a) & (dy["b"] == b)].set_index("year").sort_index()
        ba = dy[(dy["a"] == b) & (dy["b"] == a)].set_index("year").sort_index()
        if ab.empty:
            raise LookupError(f"no records for {a}-{b}; actors: {sorted(set(dy['a']))}")
        trade_cols = [c for c in ("tradeflow_baci", "tradeflow_imf_o", "tradeflow_comtrade_o") if c in ab]
        tr = None
        for c in trade_cols:
            tr = ab[c] if tr is None else tr.fillna(ab[c])
        trb = None
        for c in trade_cols:
            trb = ba[c] if trb is None else trb.fillna(ba[c])
        t = pd.DataFrame({
            "any_pact_atop": ab.get("atop_atopally"), "defence_pact_atop": ab.get("atop_defense"),
            "defence_pact_cow": ab.get("cow_defense"), "mid_onsets": ab.get("mid_onsets"),
            "mid_max_hostility": ab.get("mid_max_hostility"), "ucdp_interstate_intensity": ab.get("ucdp_interstate_intensity"),
            "un_idealpoint_distance": ab.get("un_idealpoint_distance"),
            "dipl_rep_b_in_a": ab.get("dipl_rep_b_in_a"), "dca_any": ab.get("dca_any"),
            "exports_a_to_b_kusd": tr, "exports_b_to_a_kusd": trb, "trade_agreement": ab.get("fta_wto"),
            "a_portfolio_in_b_usd": ab.get("pi_total_usd"), "b_portfolio_in_a_usd": ba.get("pi_total_usd"),
            "a_direct_inv_in_b_usd": ab.get("di_usd"), "b_direct_inv_in_a_usd": ba.get("di_usd"),
            "a_bank_claims_on_b_usd": ab.get("bank_claims_usd"), "b_bank_claims_on_a_usd": ba.get("bank_claims_usd"),
            "banks_in_a_claims_on_b_usd": ab.get("lbs_claims_usd"), "banks_in_a_liabs_to_b_usd": ab.get("lbs_liabs_usd"),
            "banks_in_b_claims_on_a_usd": ba.get("lbs_claims_usd"), "banks_in_b_liabs_to_a_usd": ba.get("lbs_liabs_usd"),
            "both_wto": (ab.get("wto_o") * ab.get("wto_d")) if "wto_o" in ab else None})
        monthly = None
        if (d / "dyad_month_trade.parquet").exists():
            m = pd.read_parquet(d / "dyad_month_trade.parquet")
            mab = m[(m["a"] == a) & (m["b"] == b)].set_index("month")["exports_fob_usd"].sort_index()
            mba = m[(m["a"] == b) & (m["b"] == a)].set_index("month")["exports_fob_usd"].sort_index()
            # IMF annual exports (thousand USD) fill years after the Gravity data ends
            for col, ser in (("exports_a_to_b_kusd", mab), ("exports_b_to_a_kusd", mba)):
                yr = ser.groupby(ser.index.year).agg(["sum", "count"])
                full = (yr["sum"] / 1000).where(yr["count"] == 12)
                t[col] = t[col].combine_first(full.reindex(t.index)) if col in t else full
            if len(mab) or len(mba):
                last = max(x.index.max() for x in (mab, mba) if len(x))
                def yoy(x):
                    x = x[x.index <= last]
                    a12, p12 = x.iloc[-12:].sum(), x.iloc[-24:-12].sum()
                    return round(float(a12 / p12 - 1), 4) if len(x) >= 24 and p12 > 0 else None
                monthly = {"last_month": str(last.date()), "source": "IMF IMTS, exports FOB in USD as reported by the exporter",
                           "a_to_b_last_12m_yoy": yoy(mab), "b_to_a_last_12m_yoy": yoy(mba),
                           "months": [[str(i.date()), None if pd.isna(mab.get(i)) else float(mab.get(i)),
                                       None if pd.isna(mba.get(i)) else float(mba.get(i))]
                                      for i in pd.date_range(last - pd.offsets.MonthEnd(35), last, freq="ME")],
                           "months_cols": ["month", "exports_a_to_b_usd", "exports_b_to_a_usd"]}
        if start:
            t = t[t.index >= start]
        if end:
            t = t[t.index <= end]
        # tit-for-tat summaries on full calendar years, each inside its source's coverage only
        full = t.reindex(range(int(t.index.min()), int(t.index.max()) + 1))
        trade = full["exports_a_to_b_kusd"].add(full["exports_b_to_a_kusd"], fill_value=0).where(
            full[["exports_a_to_b_kusd", "exports_b_to_a_kusd"]].notna().any(axis=1))
        dtrade = np.log(trade.where(trade > 0)).diff().shift(-1)  # change into the next calendar year
        dun = full["un_idealpoint_distance"].diff().shift(-1)

        def tit_for_tat(event: pd.Series, lo: int, hi: int, label: str) -> dict:
            yrs = full.index[(full.index >= lo) & (full.index <= hi)]
            ev = (event.reindex(yrs).fillna(0) > 0)  # inside coverage, no record means no event
            nxt = ev.shift(-1).iloc[:-1]
            e0 = ev.iloc[:-1]
            f = lambda x: float(x) if pd.notna(x) else None
            dt, du = dtrade.reindex(yrs), dun.reindex(yrs)
            return {"window": f"{label} {yrs.min()}-{yrs.max()}" if len(yrs) else label, "event_years": int(ev.sum()),
                    "p_event_next_year_given_event": f(nxt[e0].mean()) if e0.any() else None,
                    "p_event_next_year_given_none": f(nxt[~e0].mean()) if (~e0).any() else None,
                    "mean_log_trade_change_after_event_year": f(dt[ev].mean()) if ev.any() else None,
                    "mean_log_trade_change_other_years": f(dt[~ev].mean()),
                    "mean_un_distance_change_after_event_year": f(du[ev].mean()) if ev.any() else None,
                    "mean_un_distance_change_other_years": f(du[~ev].mean())}
        summary = {"militarised_disputes_cow": tit_for_tat(full["mid_onsets"], 1816, 2014, "COW MID onsets"),
                   "armed_conflict_ucdp": tit_for_tat(full["ucdp_interstate_intensity"], 1946, 2025,
                                                      "UCDP interstate conflict"),
                   "years_with_any_atop_pact": int((t["any_pact_atop"] == 1).sum()),
                   "first_year": int(t.index.min()), "last_year": int(t.index.max())}
        caps = {}
        if (d / "state_year.parquet").exists():
            st = pd.read_parquet(d / "state_year.parquet")
            for c in (a, b):
                s_ = st[st["iso3"] == c].set_index("year")
                if len(s_):
                    caps[c] = _thin([[int(y), r.get("milex_thousand_usd_current"), r.get("mil_personnel_thousand"), r.get("cinc")]
                                     for y, r in s_.iterrows()], 60)
        rows = [[int(y), *[(None if pd.isna(v) else (round(float(v), 4) if isinstance(v, float) else v)) for v in r]]
                for y, r in t.iterrows()]
        return {"a": a, "b": b, "columns": ["year", *t.columns], "years": _thin(rows, 120), "summary": summary,
                "monthly_trade": monthly,
                "capabilities_cols": ["year", "milex_thousand_usd_current", "personnel_thousand", "cinc"],
                "capabilities": caps,
                "note": "any_pact_atop counts any ATOP agreement (defence, offence, neutrality, non-aggression or "
                        "consultation), so rivals can have one (e.g. India-Pakistan non-aggression accords). "
                        "Hostility: 1 none, 2 threat, 3 display, 4 use of force, 5 war. Missing means not covered "
                        "(e.g. disputes after 2014, alliances after 2018, trade after 2021), not zero. Summaries are "
                        "descriptive conditional frequencies, not causal estimates. Sources and licences: "
                        "data/curated/dyads/SOURCES.csv."}

    def market_regimes(self, countries: list[str] | None = None, history_months: int = 60):
        d = self.root / "curated" / "regimes"
        if not (d / "country_volatility.parquet").exists():
            raise LookupError("regime models not built: python -m country_data regimes")
        v = pd.read_parquet(d / "country_volatility.parquet")
        prm = pd.read_parquet(d / "country_regime_params.parquet")
        pr = pd.read_parquet(d / "country_regimes.parquet")
        if countries:
            cs = [c.upper() for c in countries]
            v, prm, pr = v[v["iso3"].isin(cs)], prm[prm["iso3"].isin(cs)], pr[pr["iso3"].isin(cs)]
        keep = ["iso3", "code", "first", "last", "ann_vol", "hill_tail_index", "garch_persistence", "garch_half_life_days",
                "garch_longrun_vol_ann", "garch_latest_vol_ann", "gjr_gamma", "garch_nu"]
        hist = {}
        for iso3, g in pr.sort_values("month").groupby("iso3"):
            g = g.tail(history_months) if history_months else g.iloc[0:0]
            hist[iso3] = [[str(pd.Timestamp(m).date()), round(float(p), 3)] for m, p in zip(g["month"], g["p_high_vol"])]
        latest = pr.sort_values("month").groupby("iso3").tail(1).set_index("iso3")["p_high_vol"].round(3).to_dict()
        return {"volatility": v[[c for c in keep if c in v]].round(4).astype(object).where(v[[c for c in keep if c in v]].notna(), None).to_dict("records"),
                "regimes": prm.round(3).to_dict("records"), "latest_p_high_vol": latest, "p_high_vol_history": hist,
                "note": "Monthly means and volatilities in %; durations in months; GARCH on daily log returns. "
                        "Parameters are fitted on each full sample (not point in time)."}

    def earnings_release(self, ticker: str, n: int = 1, max_chars: int = 12000):
        from country_data.filings.sec_earnings_docs import latest
        docs = latest(self.root, ticker, n=n, max_chars=max_chars)
        if not docs:
            raise LookupError(f"no stored earnings release for {ticker} yet (download still running, or not a US filer)")
        return {"ticker": ticker.upper(), "releases": docs,
                "note": "Text as filed with the SEC; numbers in it are the company's own (unaudited release)."}

    def related_data(self, kind: str, id: str):
        from country_data.app.knowledge import related
        return related(self, kind, id)

    def correlations(self, items: list[str], start: str | None = None, transform: str = "change"):
        from country_data.app.knowledge import correlations
        return correlations(self.data(), items, start, transform)

    def country_card(self, iso3: str):
        from country_data.app.knowledge import card
        sc = self.root / "curated" / "scorecard" / "scorecard.parquet"
        return card(self.data(), iso3.upper(), pd.read_parquet(sc) if sc.exists() else None)

    def data_coverage(self):
        cov = self.markets().coverage
        path = self.root / "curated" / "verify" / "summary.parquet"
        ver = pd.read_parquet(path).drop(columns="as_of", errors="ignore").to_dict("records") if path.exists() else []
        return {"coverage": cov.to_dict("records") if len(cov) else [], "verification": ver[:60]}


# ---------------------------------------------------------------- the loop

def api_key(name: str = "anthropic_api_key") -> str | None:
    if os.environ.get(name.upper()):
        return os.environ[name.upper()]
    if CONFIG.exists():
        return tomllib.loads(CONFIG.read_text()).get(name) or None
    return None


def provider() -> str | None:
    """Who answers: Claude when its key is set, else OpenAI when its key is set, else nobody online."""
    return "claude" if api_key() else "openai" if api_key("openai_api_key") else None


class Sessions:
    """Conversations in memory (full content blocks, so thinking and tool turns go back unchanged)."""

    def __init__(self):
        self._s: OrderedDict[str, list] = OrderedDict()

    def get(self, sid: str | None) -> tuple[str, list]:
        if sid and sid in self._s:
            self._s.move_to_end(sid)
            return sid, self._s[sid]
        sid = uuid.uuid4().hex
        self._s[sid] = []
        while len(self._s) > MAX_SESSIONS:
            self._s.popitem(last=False)
        return sid, self._s[sid]

    def drop(self, sid: str) -> None:
        self._s.pop(sid, None)


def _context_line(ctx: dict | None) -> str:
    if not ctx:
        return ""
    keep = {k: v for k, v in ctx.items() if k in ("tab", "country", "codes", "symbol", "filters") and v}
    return f"[Viewer context: {json.dumps(keep, ensure_ascii=False)[:600]}]\n" if keep else ""


def _summary(name: str, args: dict) -> str:
    bits = [f"{k}={v}" for k, v in args.items() if v not in (None, "", [], {})]
    return f"{name}({', '.join(bits)[:160]})"


def run_turn(messages: list, tools: Tools, step: Callable[[list], Iterator[dict]]) -> Iterator[dict]:
    """Drive one question to an answer. `step(messages)` streams one model response: it yields UI events and
    finally {"type": "_final", "message": <Message>}. Tool calls are run here and the results sent back."""
    for _ in range(MAX_ROUNDS):
        final = None
        for ev in step(messages):
            if ev["type"] == "_final":
                final = ev["message"]
            else:
                yield ev
        if final is None:
            yield {"type": "error", "message": "no response"}
            return
        messages.append({"role": "assistant", "content": final.content})
        if final.stop_reason == "refusal":
            yield {"type": "error", "message": "The model declined this request."}
            return
        uses = [b for b in final.content if getattr(b, "type", None) == "tool_use"]
        if final.stop_reason == "pause_turn":
            continue
        if not uses:
            yield {"type": "done", "stop_reason": final.stop_reason}
            return
        if final.stop_reason == "max_tokens":  # a cut-off tool input parses as a partial object: never run it
            yield {"type": "error", "message": "The answer hit the length limit; ask a narrower question."}
            messages.pop()
            return
        results = []
        for b in uses:
            args = b.input if isinstance(b.input, dict) else {}
            ok, text = tools.run(b.name, args) if isinstance(b.input, dict) else (
                False, json.dumps({"error": "invalid input: not an object"}))
            yield {"type": "tool_result", "id": b.id, "name": b.name, "summary": _summary(b.name, args), "ok": ok}
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": text, **({} if ok else {"is_error": True})})
        messages.append({"role": "user", "content": results})
    yield {"type": "error", "message": f"Stopped after {MAX_ROUNDS} tool rounds; ask a narrower question."}


def claude_step(client, tools: Tools) -> Callable[[list], Iterator[dict]]:
    """One streamed Messages API call: Claude Opus 5.5, adaptive thinking (always on for this model), effort set
    explicitly, server-side refusal fallback, the tools and system prompt cached."""
    defs = tools.definitions()
    system = system_prompt(tools)

    def step(messages: list) -> Iterator[dict]:
        with client.beta.messages.stream(
            model=MODEL, max_tokens=MAX_TOKENS, system=system, tools=defs, messages=messages,
            thinking={"type": "adaptive"}, output_config={"effort": EFFORT},
            betas=[FALLBACK_BETA], fallbacks="default", cache_control={"type": "ephemeral"},
        ) as stream:
            for event in stream:
                if event.type == "text":
                    yield {"type": "text", "text": event.text}
                elif event.type == "content_block_start":
                    kind = event.content_block.type
                    if kind == "thinking":
                        yield {"type": "status", "text": "Thinking"}
                    elif kind == "tool_use":
                        yield {"type": "tool_start", "id": event.content_block.id, "name": event.content_block.name}
            yield {"type": "_final", "message": stream.get_final_message()}
    return step


def system_prompt(tools: Tools) -> str:
    from country_data.app.knowledge import load_atlas
    atlas = load_atlas(tools.root)
    return SYSTEM + ("\n\nThe store atlas below summarises everything held and the latest picture; use it to "
                     "orient, and the tools for exact values and dates.\n\n" + atlas if atlas else "")


def _close(messages: list) -> None:
    """A turn that ended mid-tool-call can't be continued: keep the history consistent for the next question.
    (No yield here: this also runs when the browser disconnects and the generator is closed.)"""
    while messages and messages[-1]["role"] == "assistant" and isinstance(messages[-1]["content"], list) and any(
            getattr(b, "type", None) == "tool_use" for b in messages[-1]["content"]):
        messages.pop()


def _with_openai(messages: list, tools: Tools) -> Iterator[dict]:
    from country_data.app.openai_chat import OpenAIError, openai_step
    started = time.time()
    try:
        yield from run_turn(messages, tools, openai_step(api_key("openai_api_key") or "", tools, system_prompt(tools)))
        yield {"type": "timing", "seconds": round(time.time() - started, 1)}
    except OpenAIError as e:
        yield {"type": "error", "message": str(e), **({"code": e.code} if e.code else {})}
    finally:
        _close(messages)


def chat(sessions: Sessions, tools: Tools, sid: str | None, question: str, context: dict | None = None,
         client=None, focus: dict | None = None) -> Iterator[dict]:
    """Events for one question: session, status, tool_start, tool_result, text, done or error."""
    who = "claude" if client else provider()
    if who is None:
        # no key: Resurrection AI's local mode (a small model on this computer chooses the lookup; local_chat.py)
        from country_data.app.local_chat import local_chat, local_status
        if local_status():
            yield from local_chat(tools, sessions, sid, question)
            return
        yield {"type": "error", "code": "no_key",
               "message": "No mode is available: start the local model (make local-ai), or add "
                          "anthropic_api_key = \"...\" or openai_api_key = \"...\" to config/local.toml (git-ignored; read on each question)."}
        return
    sid, messages = sessions.get(sid)
    yield {"type": "session", "id": sid}
    brief = ""
    if focus and focus.get("kind"):
        from country_data.app.knowledge import scoped_brief
        yield {"type": "status", "text": f"Reading the selected data ({focus.get('scope') or 'item'})"}
        brief = scoped_brief(tools, focus)
    messages.append({"role": "user", "content": brief + _context_line(context) + question.strip()[:4000]})
    if who == "openai":
        yield from _with_openai(messages, tools)
        return
    import anthropic
    client = client or anthropic.Anthropic(api_key=api_key())
    started = time.time()
    try:
        yield from run_turn(messages, tools, claude_step(client, tools))
        yield {"type": "timing", "seconds": round(time.time() - started, 1)}
    except anthropic.AuthenticationError:
        yield {"type": "error", "code": "bad_key", "message": "The API key was rejected (401)."}
    except anthropic.RateLimitError:
        yield {"type": "error", "message": "Rate limited by the API; try again in a minute."}
    except anthropic.APIStatusError as e:
        yield {"type": "error", "message": f"API error {e.status_code}: {str(e.message)[:200]}"}
    except anthropic.APIConnectionError:
        yield {"type": "error", "message": "Could not reach the API (network)."}
    except ValueError as e:  # tool input JSON the SDK could not parse at all
        yield {"type": "error", "message": f"Malformed tool call ({str(e)[:120]}); ask again."}
    finally:
        _close(messages)
