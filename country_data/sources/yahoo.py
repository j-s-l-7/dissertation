"""Yahoo Finance via yfinance.

Indices: unadjusted Close, which for an index is the price (or performance) index itself.
ETFs used as sector proxies: Adj Close (dividend-adjusted), so returns approximate total return.
Yahoo's own instrument name is kept in .attrs["source_name"] so ticker-to-sector mappings can be checked.
"""
from __future__ import annotations

import time

import pandas as pd

LICENCE = ("Yahoo Finance via yfinance: personal research use only; not for redistribution "
           "(check Yahoo terms before publishing data)")
ADJUSTED_KINDS = {"etf_total_return"}  # etf_price uses unadjusted Close
_last_call = 0.0


class NoData(Exception):
    pass


def fetch(source_code: str, kind: str = "price_index", min_interval: float = 1.0) -> pd.Series:
    global _last_call
    import yfinance as yf

    wait = min_interval - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()
    t = yf.Ticker(source_code)
    df = t.history(period="max", auto_adjust=False)
    col = "Adj Close" if kind in ADJUSTED_KINDS else "Close"
    if df is None or df.empty or col not in df:
        raise NoData(f"yahoo returned no rows for {source_code}")
    out = df[col]
    if col == "Adj Close" and (out.dropna() <= 0).any():
        raise NoData(f"{source_code}: Yahoo's Adj Close has {(out <= 0).sum()} non-positive values; "
                     "use kind etf_price (unadjusted Close) for this ticker")
    meta = getattr(t, "history_metadata", None) or {}
    out.attrs["source_name"] = meta.get("longName") or meta.get("shortName") or ""
    return out
