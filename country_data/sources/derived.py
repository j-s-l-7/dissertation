"""Series computed from stored series. Expression format: "<code A> - <code B>" (aligned on common dates).
Used for sovereign spreads, e.g. GBR 10Y minus US 10Y, because free corporate/sovereign spread data does
not exist outside the US (and FRED's ICE BofA spreads are truncated to 3 years and not reproducible)."""
from __future__ import annotations

import pandas as pd

from country_data.core.store import Series, Store


def compute(expr: str, store: Store, by_code: dict[str, Series]) -> pd.Series:
    a, op, b = expr.split()
    if op != "-":
        raise ValueError(f"unsupported operator in {expr!r}")
    left, right = (store.read(by_code[c]) for c in (a, b))
    if left.empty or right.empty:
        raise ValueError(f"inputs not stored yet for {expr!r}; fetch them first")
    out = (left - right).dropna()
    out.attrs["source_name"] = expr
    return out
