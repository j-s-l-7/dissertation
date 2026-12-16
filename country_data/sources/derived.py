"""Series computed from stored series. Expression format: "<code A> - <code B>" (aligned on common dates).
Used for sovereign spreads, e.g. GBR 10Y minus US 10Y, because free corporate/sovereign spread data does
not exist outside the US (and FRED's ICE BofA spreads are truncated to 3 years and not reproducible).

An operand may be "<code A1>|<code A2>": A1, continued by A2 on the dates after A1's last one. Use it only where
the two agree on their overlap (say how well in the series' description), e.g. the OECD UK 3-month rate, which
stops in Feb 2026, continued by the BoE 3-month OIS rate."""
from __future__ import annotations

import pandas as pd

from country_data.core.store import Series, Store


def _operand(term: str, store: Store, by_code: dict[str, Series]) -> pd.Series:
    parts = [store.read(by_code[c]) for c in term.split("|")]
    out = parts[0]
    for nxt in parts[1:]:
        out = nxt if out.empty else pd.concat([out, nxt[nxt.index > out.index.max()]])
    return out


def compute(expr: str, store: Store, by_code: dict[str, Series]) -> pd.Series:
    a, op, b = expr.split()
    if op != "-":
        raise ValueError(f"unsupported operator in {expr!r}")
    left, right = (_operand(c, store, by_code) for c in (a, b))
    if left.empty or right.empty:
        raise ValueError(f"inputs not stored yet for {expr!r}; fetch them first")
    out = (left - right).dropna()
    out.attrs["source_name"] = expr
    return out
