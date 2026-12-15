"""Synthetic question -> tool-call data for the tool-call adapter (config/dl_prereg.toml [language_model]).

Templates per tool are split into 'train' and 'heldout' phrasings; entities (countries, series codes, company
symbols, US tickers) are split 80/20 by a stable hash, and held-out entities never appear in training. Outputs, in
data/curated/dl/slm/: train.jsonl, eval_templates.jsonl (held-out phrasings, training entities) and
eval_entities.jsonl (training phrasings, held-out entities). The hand-written set is config/slm_handwritten.jsonl.

    ../venv/bin/python scripts/models/dl/slm_data.py
"""
from __future__ import annotations

import hashlib
import random
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from slm_common import DATA, SLM_DIR, tool_specs, validate, write_jsonl  # noqa: E402

COUNTRIES = {"ARE": "the UAE", "AUS": "Australia", "BRA": "Brazil", "CAN": "Canada", "CHE": "Switzerland",
             "CHN": "China", "DEU": "Germany", "FRA": "France", "GBR": "the UK", "HKG": "Hong Kong",
             "IDN": "Indonesia", "IND": "India", "IRL": "Ireland", "ISR": "Israel", "ITA": "Italy", "JPN": "Japan",
             "KOR": "South Korea", "MEX": "Mexico", "NLD": "the Netherlands", "SAU": "Saudi Arabia",
             "SGP": "Singapore", "SWE": "Sweden", "TWN": "Taiwan", "USA": "the US", "VNM": "Vietnam",
             "ZAF": "South Africa"}
ACTORS = {**COUNTRIES, "RUS": "Russia", "UKR": "Ukraine", "IRN": "Iran", "PAK": "Pakistan", "TUR": "Turkey",
          "POL": "Poland", "ARG": "Argentina", "EGY": "Egypt", "NGA": "Nigeria", "QAT": "Qatar"}
SECTORS = ["Basic Materials", "Communication Services", "Consumer Cyclical", "Consumer Defensive", "Energy",
           "Financial Services", "Healthcare", "Industrials", "Real Estate", "Technology", "Utilities"]
TOPICS = {"policy rate": "Interest rates and credit", "10-year yield": "Interest rates and credit",
          "inflation": "Macroeconomy", "GDP growth": "Macroeconomy", "unemployment": "Macroeconomy",
          "current account": "Macroeconomy", "credit gap": "Interest rates and credit",
          "debt service ratio": "Interest rates and credit", "real effective exchange rate": "Currencies",
          "house prices": "Macroeconomy", "military spending": "Politics and governance",
          "geopolitical risk": "Politics and governance", "economic policy uncertainty": "Politics and governance",
          "government debt": "Macroeconomy", "exports": "Macroeconomy", "oil price": "Commodities",
          "equity index": "Equity markets", "exchange rate": "Currencies"}
METRICS = {"revenue": "revenue", "net income": "net_income", "operating income": "operating_income",
           "free cash flow inputs (operating cash flow and capex)": ["operating_cash_flow", "capex"],
           "diluted EPS": "eps_diluted", "R&D spending": "rnd", "total debt": "long_term_debt",
           "cash": "cash", "dividends paid": "dividends_paid", "gross profit": "gross_profit"}
SIGNALS = {"momentum": "mom_12_1", "short-term reversal": "rev", "low volatility": "vol_3m",
           "low beta": "beta_36m", "illiquidity": "amihud_3m", "52-week high": "high52"}
WINDOWS = {"1y": ["one year", "the last year", "1 year"], "3y": ["three years", "3 years"],
           "5y": ["five years", "5 years"], "10y": ["ten years", "10 years", "a decade"]}
FREQ = ["monthly", "quarterly", "annual"]


def heldout(key: str) -> bool:
    return int(hashlib.md5(key.encode()).hexdigest(), 16) % 5 == 0  # stable 20% of entities never trained on


def pools() -> dict:
    s = pd.read_parquet(DATA / "curated" / "series.parquet", columns=["code", "country_iso3", "layer", "name"])
    s = s[s["country_iso3"].isin(COUNTRIES) & s["layer"].isin(
        ["macro", "macro_ext", "rates", "yields", "fx", "indices_broad", "credit", "fin_cycle", "uncertainty_m",
         "political", "defence", "fx_eer"])]
    c = pd.read_parquet(DATA / "curated" / "equity" / "company.parquet", columns=["symbol", "iso3", "name", "market_cap"])
    c = c[c["name"].notna() & c["iso3"].isin(COUNTRIES)].sort_values("market_cap", ascending=False)
    big = c.groupby("iso3").head(25)
    us = c[(c["iso3"] == "USA") & ~c["symbol"].str.contains(r"[.\-]", regex=True)].head(300)
    out = {}
    for split in ("train", "heldout"):
        want = split == "heldout"
        out[split] = {
            "country": [k for k in COUNTRIES if heldout("c:" + k) == want],
            "actor": [k for k in ACTORS if heldout("c:" + k) == want],
            "series": [r for r in s.itertuples() if heldout("s:" + r.code) == want],
            "company": [r for r in big.itertuples() if heldout("e:" + r.symbol) == want],
            "ticker": [r for r in us.itertuples() if heldout("e:" + r.symbol) == want],
        }
    return out


def _short(name: str) -> str:
    return name.replace(", Inc.", "").replace(" Inc.", "").replace(" Corporation", "").replace(", Ltd.", "").strip()


# Each template: (tool, phrasing split, builder(rng, E) -> (question, arguments)).
def templates():
    T = []

    def add(tool, split):
        def deco(f):
            T.append((tool, split, f))
            return f
        return deco

    # ---- search_series
    @add("search_series", "train")
    def _(r, E):
        c, t = r.choice(E["country"]), r.choice(list(TOPICS))
        return f"Which series do you have on {t} for {COUNTRIES[c]}?", {"query": t, "country": c}

    @add("search_series", "train")
    def _(r, E):
        c, t = r.choice(E["country"]), r.choice(list(TOPICS))
        return f"Find the code for {COUNTRIES[c]}'s {t}.", {"query": t, "country": c}

    @add("search_series", "train")
    def _(r, E):
        t = r.choice(list(TOPICS))
        return f"Search the country data for {t}.", {"query": t}

    @add("search_series", "train")
    def _(r, E):
        c, t, k = r.choice(E["country"]), r.choice(list(TOPICS)), r.choice([5, 10, 20])
        return f"List up to {k} series about {t} in {COUNTRIES[c]}.", {"query": t, "country": c, "limit": k}

    @add("search_series", "train")
    def _(r, E):
        t = r.choice(list(TOPICS))
        return f"In the {TOPICS[t]} domain, what series mention {t}?", {"query": t, "domain": TOPICS[t]}

    @add("search_series", "heldout")
    def _(r, E):
        c, t = r.choice(E["country"]), r.choice(list(TOPICS))
        return f"I don't know the code for {t} in {COUNTRIES[c]}; can you look it up?", {"query": t, "country": c}

    @add("search_series", "heldout")
    def _(r, E):
        t = r.choice(list(TOPICS))
        return f"Is there anything on {t} in the store?", {"query": t}

    # ---- get_series
    @add("get_series", "train")
    def _(r, E):
        s = r.choice(E["series"])
        return f"Show me {s.code}.", {"code": s.code}

    @add("get_series", "train")
    def _(r, E):
        s, y = r.choice(E["series"]), r.randint(1990, 2020)
        return f"Get {s.code} from {y} onwards.", {"code": s.code, "start": f"{y}-01-01"}

    @add("get_series", "train")
    def _(r, E):
        s, y1 = r.choice(E["series"]), r.randint(1985, 2015)
        y2 = r.randint(y1 + 2, 2025)
        return f"Pull {s.code} between {y1} and {y2}.", {"code": s.code, "start": f"{y1}-01-01", "end": f"{y2}-12-31"}

    @add("get_series", "train")
    def _(r, E):
        s, f = r.choice(E["series"]), r.choice(FREQ)
        return f"Give me {s.code} at {f} frequency.", {"code": s.code, "frequency": f}

    @add("get_series", "train")
    def _(r, E):
        s = r.choice(E["series"])
        return f"Show {s.code} converted to rupees.", {"code": s.code, "inr": True}

    @add("get_series", "heldout")
    def _(r, E):
        s, y = r.choice(E["series"]), r.randint(1995, 2020)
        return f"What does {s.code} look like since {y}, in INR?", {"code": s.code, "start": f"{y}-01-01", "inr": True}

    @add("get_series", "heldout")
    def _(r, E):
        s, f = r.choice(E["series"]), r.choice(FREQ)
        return f"I need the {f} observations of {s.code}.", {"code": s.code, "frequency": f}

    # ---- screen_companies
    @add("screen_companies", "train")
    def _(r, E):
        c = r.choice(E["country"])
        return f"List the largest companies in {COUNTRIES[c]}.", {"filters": {"iso3": [c]}, "sort": "market_cap_usd", "descending": True}

    @add("screen_companies", "train")
    def _(r, E):
        c, sec = r.choice(E["country"]), r.choice(SECTORS)
        return (f"Which {sec} companies in {COUNTRIES[c]} have the highest 5-year return?",
                {"filters": {"iso3": [c], "sector": [sec]}, "sort": "ret_5y", "descending": True})

    @add("screen_companies", "train")
    def _(r, E):
        w = r.choice(["bank", "steel", "pharma", "energy", "motor", "insurance", "telecom", "power", "cement"])
        return f"Find companies whose name contains '{w}'.", {"query": w}

    @add("screen_companies", "train")
    def _(r, E):
        c = r.choice(E["country"])
        return f"How many companies per sector are there in {COUNTRIES[c]}?", {"filters": {"iso3": [c]}, "count_by": "sector"}

    @add("screen_companies", "train")
    def _(r, E):
        c, p = r.choice(E["country"]), r.choice([10, 20, 30, 50, 100])
        return (f"Show {COUNTRIES[c]} stocks with a 1-year return above {p}%.",
                {"filters": {"iso3": [c]}, "ranges": {"ret_1y": [p / 100, None]}})

    @add("screen_companies", "heldout")
    def _(r, E):
        c, sec, k = r.choice(E["country"]), r.choice(SECTORS), r.choice([5, 10, 20])
        return (f"Top {k} {sec} names in {COUNTRIES[c]} by market cap?",
                {"filters": {"iso3": [c], "sector": [sec]}, "sort": "market_cap_usd", "descending": True, "limit": k})

    @add("screen_companies", "heldout")
    def _(r, E):
        c = r.choice(E["country"])
        return f"Break down {COUNTRIES[c]}'s listed companies by industry.", {"filters": {"iso3": [c]}, "count_by": "industry"}

    # ---- company_detail
    @add("company_detail", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Tell me everything you have on {_short(e.name)} ({e.symbol}).", {"symbol": e.symbol}

    @add("company_detail", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"What is stored about {e.symbol}?", {"symbol": e.symbol}

    @add("company_detail", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Company profile for {e.symbol}, please.", {"symbol": e.symbol}

    @add("company_detail", "heldout")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Give me the full record for {e.symbol}.", {"symbol": e.symbol}

    # ---- company_prices
    @add("company_prices", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Monthly prices for {e.symbol}.", {"symbol": e.symbol, "frequency": "monthly"}

    @add("company_prices", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Annual returns of {e.symbol} in rupees.", {"symbol": e.symbol, "frequency": "annual", "inr": True}

    @add("company_prices", "train")
    def _(r, E):
        e, y = r.choice(E["company"]), r.randint(2000, 2022)
        return f"Price history of {e.symbol} since {y}.", {"symbol": e.symbol, "start": f"{y}-01-01"}

    @add("company_prices", "heldout")
    def _(r, E):
        e = r.choice(E["company"])
        return f"How did {e.symbol} do year by year?", {"symbol": e.symbol, "frequency": "annual"}

    # ---- sec_financials
    @add("sec_financials", "train")
    def _(r, E):
        e, n = r.choice(E["ticker"]), r.randint(3, 10)
        return (f"Revenue and net income of {e.symbol} for the last {n} years.",
                {"ticker": e.symbol, "metrics": ["revenue", "net_income"], "years": n})

    @add("sec_financials", "train")
    def _(r, E):
        e = r.choice(E["ticker"])
        return f"SEC financials for {e.symbol}.", {"ticker": e.symbol}

    @add("sec_financials", "train")
    def _(r, E):
        e, (w, m) = r.choice(E["ticker"]), r.choice(list(METRICS.items()))
        return f"What is {e.symbol}'s {w} from its SEC filings?", {"ticker": e.symbol, "metrics": m if isinstance(m, list) else [m]}

    @add("sec_financials", "heldout")
    def _(r, E):
        e, n, (w, m) = r.choice(E["ticker"]), r.randint(3, 12), r.choice(list(METRICS.items()))
        return f"Pull {n} years of {w} for {e.symbol}.", {"ticker": e.symbol, "metrics": m if isinstance(m, list) else [m], "years": n}

    # ---- market_returns
    @add("market_returns", "train")
    def _(r, E):
        c, (w, words) = r.choice(E["country"]), r.choice(list(WINDOWS.items()))
        return f"Returns by sector in {COUNTRIES[c]} over {r.choice(words)}.", {"window": w, "countries": [c]}

    @add("market_returns", "train")
    def _(r, E):
        a, b = r.sample(E["country"], 2)
        w, words = r.choice(list(WINDOWS.items()))
        return (f"Compare equal-weight returns of {COUNTRIES[a]} and {COUNTRIES[b]} over {r.choice(words)}.",
                {"window": w, "stat": "ew", "countries": [a, b]})

    @add("market_returns", "train")
    def _(r, E):
        sec, (w, words) = r.choice(SECTORS), r.choice(list(WINDOWS.items()))
        return (f"Median {sec} returns across markets over {r.choice(words)}, in INR.",
                {"window": w, "stat": "median", "ccy": "inr", "sectors": [sec]})

    @add("market_returns", "heldout")
    def _(r, E):
        c, sec, (w, words) = r.choice(E["country"]), r.choice(SECTORS), r.choice(list(WINDOWS.items()))
        return (f"How have {sec} stocks in {COUNTRIES[c]} done over {r.choice(words)}?",
                {"window": w, "countries": [c], "sectors": [sec]})

    # ---- market_index
    @add("market_index", "train")
    def _(r, E):
        c = r.choice(E["country"])
        return f"Index of the whole {COUNTRIES[c]} market.", {"iso3": c, "sector": "All sectors (listed today)"}

    @add("market_index", "train")
    def _(r, E):
        c, sec = r.choice(E["country"]), r.choice(SECTORS)
        return f"{sec} index for {COUNTRIES[c]} in rupees.", {"iso3": c, "sector": sec, "ccy": "inr"}

    @add("market_index", "train")
    def _(r, E):
        c, sec = r.choice(E["country"]), r.choice(SECTORS)
        return f"Median-based {sec} index in {COUNTRIES[c]}.", {"iso3": c, "sector": sec, "stat": "median"}

    @add("market_index", "heldout")
    def _(r, E):
        c, sec = r.choice(E["country"]), r.choice(SECTORS)
        return f"Build me a bottom-up index of {COUNTRIES[c]}'s {sec} companies.", {"iso3": c, "sector": sec}

    # ---- company_characteristics
    @add("company_characteristics", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Momentum and volatility history of {e.symbol}.", {"symbol": e.symbol, "columns": ["mom_12_1", "vol_3m"]}

    @add("company_characteristics", "train")
    def _(r, E):
        e, y = r.choice(E["company"]), r.randint(2000, 2022)
        return f"Characteristics of {e.symbol} since {y}.", {"symbol": e.symbol, "start": f"{y}-01-01"}

    @add("company_characteristics", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Show the bid-ask spread estimates and Amihud illiquidity of {e.symbol}.", {"symbol": e.symbol, "columns": ["spread_cs", "spread_ar", "amihud_3m"]}

    @add("company_characteristics", "heldout")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Show {e.symbol}'s beta and idiosyncratic volatility over time.", {"symbol": e.symbol, "columns": ["beta_36m", "ivol_36m"]}

    # ---- us_company_events
    @add("us_company_events", "train")
    def _(r, E):
        e = r.choice(E["ticker"])
        return f"Earnings dates and insider trades for {e.symbol}.", {"ticker": e.symbol}

    @add("us_company_events", "train")
    def _(r, E):
        e, n = r.choice(E["ticker"]), r.choice([6, 12, 24, 36, 60])
        return f"Short-sale data for {e.symbol} over the last {n} months.", {"ticker": e.symbol, "months": n}

    @add("us_company_events", "heldout")
    def _(r, E):
        e = r.choice(E["ticker"])
        return f"When does {e.symbol} report, and are insiders buying?", {"ticker": e.symbol}

    # ---- signal_returns
    @add("signal_returns", "train")
    def _(r, E):
        c, (w, s) = r.choice(E["country"]), r.choice(list(SIGNALS.items()))
        return f"How has the {w} strategy done in {COUNTRIES[c]}?", {"signal": s, "countries": [c]}

    @add("signal_returns", "train")
    def _(r, E):
        (w, s), y = r.choice(list(SIGNALS.items())), r.randint(1995, 2015)
        return f"{w[0].upper() + w[1:]} portfolio returns since {y}.", {"signal": s, "start": f"{y}-01-01"}

    @add("signal_returns", "train")
    def _(r, E):
        a, b = r.sample(E["country"], 2)
        w, s = r.choice(list(SIGNALS.items()))
        return f"Does the {w} premium exist in {COUNTRIES[a]} and {COUNTRIES[b]}?", {"signal": s, "countries": [a, b]}

    @add("signal_returns", "heldout")
    def _(r, E):
        c, (w, s) = r.choice(E["country"]), r.choice(list(SIGNALS.items()))
        return f"Is a {w} decile spread profitable in {COUNTRIES[c]}?", {"signal": s, "countries": [c]}

    # ---- country_scorecard
    @add("country_scorecard", "train")
    def _(r, E):
        y = r.randint(2000, 2024)
        return f"Country scorecard for {y}.", {"year": y}

    @add("country_scorecard", "train")
    def _(r, E):
        c, y = r.choice(E["country"]), r.randint(2000, 2024)
        return f"How did {COUNTRIES[c]} score on the country rules in {y}?", {"year": y, "countries": [c]}

    @add("country_scorecard", "train")
    def _(r, E):
        return r.choice(["Does the scorecard predict returns? Show the backtest.",
                         "Show the scorecard rules' backtest."]), {"include_backtest": True}

    @add("country_scorecard", "heldout")
    def _(r, E):
        a, b = r.sample(E["country"], 2)
        y = r.randint(2005, 2024)
        return f"Score {COUNTRIES[a]} and {COUNTRIES[b]} for {y}.", {"year": y, "countries": [a, b]}

    # ---- country_pair_history
    @add("country_pair_history", "train")
    def _(r, E):
        a, b = r.sample(E["actor"], 2)
        return f"History between {ACTORS[a]} and {ACTORS[b]}.", {"a": a, "b": b}

    @add("country_pair_history", "train")
    def _(r, E):
        a, b = r.sample(E["actor"], 2)
        y = r.randint(1900, 2010)
        return f"Trade and disputes between {ACTORS[a]} and {ACTORS[b]} since {y}.", {"a": a, "b": b, "start": y}

    @add("country_pair_history", "train")
    def _(r, E):
        a, b = r.sample(E["actor"], 2)
        return f"Were {ACTORS[a]} and {ACTORS[b]} ever allied?", {"a": a, "b": b}

    @add("country_pair_history", "heldout")
    def _(r, E):
        a, b = r.sample(E["actor"], 2)
        y1 = r.randint(1946, 1990)
        y2 = r.randint(y1 + 5, 2020)
        return f"Relations of {ACTORS[a]} with {ACTORS[b]} from {y1} to {y2}.", {"a": a, "b": b, "start": y1, "end": y2}

    # ---- market_regimes
    @add("market_regimes", "train")
    def _(r, E):
        c = r.choice(E["country"])
        return f"Volatility regime for {COUNTRIES[c]}.", {"countries": [c]}

    @add("market_regimes", "train")
    def _(r, E):
        return r.choice(["Which markets are in a high-volatility regime?", "Show GARCH estimates for every market."]), {}

    @add("market_regimes", "train")
    def _(r, E):
        a, b = r.sample(E["country"], 2)
        n = r.choice([12, 24, 60, 120])
        return (f"GARCH persistence for {COUNTRIES[a]} and {COUNTRIES[b]}, with {n} months of regime history.",
                {"countries": [a, b], "history_months": n})

    @add("market_regimes", "heldout")
    def _(r, E):
        c = r.choice(E["country"])
        return f"Is {COUNTRIES[c]}'s stock market in a stressed regime right now?", {"countries": [c]}

    # ---- earnings_release
    @add("earnings_release", "train")
    def _(r, E):
        e = r.choice(E["ticker"])
        return f"Latest earnings release of {e.symbol}.", {"ticker": e.symbol}

    @add("earnings_release", "train")
    def _(r, E):
        e, n = r.choice(E["ticker"]), r.choice([2, 3])
        return f"Last {n} earnings releases of {e.symbol}.", {"ticker": e.symbol, "n": n}

    @add("earnings_release", "heldout")
    def _(r, E):
        e = r.choice(E["ticker"])
        return f"What did {e.symbol} say in its most recent results press release?", {"ticker": e.symbol}

    # ---- related_data
    @add("related_data", "train")
    def _(r, E):
        s = r.choice(E["series"])
        return f"What else is related to series {s.code}?", {"kind": "series", "id": s.code}

    @add("related_data", "train")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Peers and related data for {e.symbol}.", {"kind": "company", "id": e.symbol}

    @add("related_data", "train")
    def _(r, E):
        c = r.choice(E["country"])
        return f"Put {COUNTRIES[c]} in context against the other countries.", {"kind": "country", "id": c}

    @add("related_data", "heldout")
    def _(r, E):
        e = r.choice(E["company"])
        return f"Show me data linked to {e.symbol}.", {"kind": "company", "id": e.symbol}

    # ---- correlations
    @add("correlations", "train")
    def _(r, E):
        a, b = r.sample(E["series"], 2)
        return f"Correlation between {a.code} and {b.code}.", {"items": [a.code, b.code]}

    @add("correlations", "train")
    def _(r, E):
        a, b = r.sample(E["company"], 2)
        return f"Correlate the stock returns of {a.symbol} and {b.symbol}.", {"items": [f"EQ:{a.symbol}", f"EQ:{b.symbol}"]}

    @add("correlations", "train")
    def _(r, E):
        a, b = r.sample(E["series"], 2)
        y = r.randint(1995, 2015)
        return f"Level correlation of {a.code} and {b.code} since {y}.", {"items": [a.code, b.code], "start": f"{y}-01-01", "transform": "level"}

    @add("correlations", "heldout")
    def _(r, E):
        a, b = r.sample(E["series"], 2)
        return f"Do {a.code} and {b.code} move together?", {"items": [a.code, b.code]}

    # ---- country_card
    @add("country_card", "train")
    def _(r, E):
        c = r.choice(E["country"])
        return f"Key readings for {COUNTRIES[c]}.", {"iso3": c}

    @add("country_card", "train")
    def _(r, E):
        c = r.choice(E["country"])
        return f"{COUNTRIES[c][0].upper() + COUNTRIES[c][1:]} country card.", {"iso3": c}

    @add("country_card", "heldout")
    def _(r, E):
        c = r.choice(E["country"])
        return f"Give me a snapshot of {COUNTRIES[c]}'s economy and markets.", {"iso3": c}

    # ---- data_coverage
    @add("data_coverage", "train")
    def _(r, E):
        return r.choice(["What data coverage do you have per market?", "How many companies have prices in each market?",
                         "Show the latest verification checks."]), {}

    @add("data_coverage", "heldout")
    def _(r, E):
        return "Which markets are covered and how complete are they?", {}

    return T


def generate(per_template_train: int = 40, per_template_eval: int = 12, seed: int = 20261205) -> dict:
    P, specs = pools(), {t["name"]: t for t in tool_specs()}
    r = random.Random(seed)
    sets = {"train": [], "eval_templates": [], "eval_entities": []}
    plan = {"train": ("train", "train", per_template_train), "eval_templates": ("heldout", "train", per_template_eval),
            "eval_entities": ("train", "heldout", per_template_eval)}
    for name, (tsplit, esplit, n) in plan.items():
        seen = set()
        for tool, split, f in templates():
            if split != tsplit:
                continue
            for _ in range(n * 3):
                if sum(1 for x in sets[name] if x["template"] == f"{tool}/{id(f)}") >= n:
                    break
                q, args = f(r, P[esplit])
                if q in seen:
                    continue
                errs = validate(args, specs[tool]["input_schema"])
                assert not errs, (tool, q, args, errs)
                seen.add(q)
                sets[name].append({"question": q, "gold": {"name": tool, "arguments": args}, "template": f"{tool}/{id(f)}"})
    train_q = {x["question"] for x in sets["train"]}
    for k in ("eval_templates", "eval_entities"):
        sets[k] = [x for x in sets[k] if x["question"] not in train_q]  # no question text shared with training
    for k, rows in sets.items():
        for x in rows:
            x["template"] = x["template"].split("/")[0]
        write_jsonl(SLM_DIR / f"{k}.jsonl", rows)
    return {k: len(v) for k, v in sets.items()}


if __name__ == "__main__":
    print(generate())
