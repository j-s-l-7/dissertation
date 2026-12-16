"""Quality %: one number for how trustworthy the stored data is, built only from checks the project already runs.

  make quality        (scripts/reports/quality_score.py; writes data/curated/quality_score.json)

Coverage (scripts/reports/track_c_score.py) says what is stored; this says how much of it passes. Seven dimensions,
each a pass rate between 0 and 1:

  timeliness       macro series whose last value is within the staleness limit for their frequency
                   (STALE_DAYS, the limit the fetch and the coverage score use)
  continuity       macro series without a gap longer than GAP_DAYS for their frequency (the viewer's rule)
  validity         macro series whose catalogue row passes the table schema (quality/schemas.py: code format,
                   frequency, dates in order, counts) and, for price-like series (PRICE_KINDS), no zero or
                   negative value
  accuracy         cross-source agreement from `verify`: OECD vs IMF share indices, BIS vs Yahoo FX, IMF vs BIS
                   rates, Taiwan and US prices against the exchanges' own files, cross-listing pairs
  price integrity  company price histories passing `verify` (duplicates, OHLC, unit switches, unrecorded splits,
                   adjustment breaks)
  point in time    economies of the coverage score with data vintages stored
  known issues     1 - the mean penalty of the data issues in config/known_issues.toml (fixed 0, screened 0.5,
                   documented 0.75, open or waiting 1). Issues about a source that is blocked or absent (ids
                   src-*, *-no-*, *coverage*) belong to the coverage score and are left out here

The overall % is a weighted mean of the dimensions; the core tier repeats the macro dimensions on the series the
coverage score names. Every threshold and weight below is a proposal of this project (see the design report),
not a published standard, and the output says so.
"""
from __future__ import annotations

import json
import tomllib
from datetime import date, datetime
from pathlib import Path

import pandas as pd

STALE_DAYS = {"D": 10, "M": 95, "Q": 280, "Y": 800}   # as country_data.quality.completion and the coverage score
GAP_DAYS = {"D": 30, "M": 70, "Q": 200, "Y": 800}     # as the viewer's seriesFlags (frontend/lib/facets.ts)
PRICE_KINDS = {"price_index", "total_return_index", "etf_total_return", "etf_price", "commodity_price", "fx_rate"}
ISSUE_PENALTY = {"fixed": 0.0, "screened": 0.5, "documented": 0.75, "open": 1.0}
WEIGHTS = {"accuracy": 25, "point_in_time": 20, "timeliness": 15, "price_integrity": 15, "continuity": 10,
           "known_issues": 10, "validity": 5}  # proposal; sums to 100
# cross-source pass rules (proposals): what counts as agreeing
PASS = {
    "oecd_index": ("correlation", ">=", 0.95),        # OECD vs IMF share price index, monthly
    # BIS vs ECB and Yahoo FX, relative difference: the median catches level and unit errors; the 99th percentile
    # mostly measures the hour each source fixes (Yahoo's close vs BIS's noon rate grows with the currency's
    # volatility), so it only has a loose cap
    "fx": (("median_abs_diff", "<=", 0.005), ("p99_abs_diff", "<=", 0.05)),
    "imf_bis": ("share_within_025", ">=", 0.90),      # IMF vs BIS rates: months within 0.25 pp
    "series": ("p99_abs_diff", "<=", 0.25),           # OECD monthly 10Y vs month-average of the daily curve, pp
}
EXTERNAL_MATCH = 0.98                                  # exchange files vs stored prices, same-day return match


def macro_checks(series: pd.DataFrame, today: date, schema_bad: set[str] | None = None) -> pd.DataFrame:
    """One row per macro series: pass (True/False) on timeliness, continuity and validity. Validity is the schema
    check (codes in schema_bad fail) and, for price-like series only, no zero or negative value (elsewhere zero and
    negative values are legitimate)."""
    s = series.copy()
    last = pd.to_datetime(s["last_date"])
    age = (pd.Timestamp(today) - last).dt.days
    s["timeliness"] = age <= s["freq"].map(STALE_DAYS).fillna(800)
    s["continuity"] = s["max_gap_days"].fillna(0) <= s["freq"].map(GAP_DAYS).fillna(800)
    positive = (s["non_positive"].fillna(0) == 0) | ~s["kind"].isin(PRICE_KINDS)
    s["validity"] = positive & ~s["code"].isin(schema_bad or set())
    return s[["code", "country_iso3", "freq", "timeliness", "continuity", "validity"]]


def _rate(x: pd.Series) -> float | None:
    x = x.dropna()
    return float(x.astype(bool).mean()) if len(x) else None


def accuracy(verify: Path) -> dict:
    """Pass rate per cross-source family (each family counts once in the dimension)."""
    out = {}
    for name, rule in PASS.items():
        p = verify / f"{name}.parquet"
        if not p.exists():
            continue
        rules = rule if isinstance(rule[0], tuple) else (rule,)
        df = pd.read_parquet(p).dropna(subset=[c for c, _, _ in rules])  # no overlap: nothing compared, not a failure
        ok = pd.Series(True, index=df.index)
        for col, op, lim in rules:
            ok &= (df[col] >= lim) if op == ">=" else (df[col] <= lim)
        if len(df):
            out[name] = float(ok.mean())
    for name in ("external_twn", "external_usa_nasdaq"):
        p = verify / f"{name}.parquet"
        if p.exists():
            out[name] = float((pd.read_parquet(p)["match_lag0"] >= EXTERNAL_MATCH).mean())
    p = verify / "pairs.parquet"
    if p.exists():
        out["pairs"] = float(1 - pd.read_parquet(p)["failed"].astype(bool).mean())
    return out


def price_integrity(verify: Path) -> tuple[float | None, dict]:
    """Share of company price histories passing `verify`, overall and per market."""
    per, n, ok = {}, 0, 0
    for p in sorted(verify.glob("prices_*.parquet")):
        f = pd.read_parquet(p, columns=["failed"])["failed"].astype(bool)
        per[p.stem.split("_", 1)[1]] = round(float(1 - f.mean()), 4)
        n, ok = n + len(f), ok + int((~f).sum())
    return (ok / n if n else None), per


def is_coverage_issue(issue_id: str) -> bool:
    """A blocked or absent source: counted by the coverage score, not as wrong data."""
    return issue_id.startswith("src-") or "-no-" in issue_id or "coverage" in issue_id


def known_issues(path: Path) -> tuple[float | None, dict]:
    issues = tomllib.load(open(path, "rb")).get("issue", []) if path.exists() else []
    issues = [i for i in issues if not is_coverage_issue(i.get("id", ""))]
    if not issues:
        return None, {}
    counts: dict[str, int] = {}
    for i in issues:
        counts[i.get("status", "open")] = counts.get(i.get("status", "open"), 0) + 1
    pen = sum(ISSUE_PENALTY.get(i.get("status", "open"), 1.0) for i in issues) / len(issues)
    return 1 - pen, counts


def combine(dims: dict[str, float | None], weights: dict[str, float] = WEIGHTS) -> float:
    """Weighted mean over the dimensions that could be measured (a missing one drops out of the denominator)."""
    have = {k: v for k, v in dims.items() if v is not None and k in weights}
    w = sum(weights[k] for k in have)
    return sum(weights[k] * v for k, v in have.items()) / w if w else 0.0


def run(root: Path, repo: Path, core_codes: set[str], economies: list[str], today: date | None = None) -> dict:
    today = today or date.today()
    curated = Path(root) / "curated"
    from country_data.quality.schemas import SERIES, failures
    table = pd.read_parquet(curated / "series.parquet")
    bad_rows = failures(SERIES, table)["index"].dropna()
    schema_bad = set(table.loc[table.index.intersection(bad_rows.astype(int)), "code"]) if len(bad_rows) else set()
    m = macro_checks(table, today, schema_bad)
    core = m[m["code"].isin(core_codes)]
    verify = curated / "verify"
    acc = accuracy(verify)
    integ, per_market = price_integrity(verify)
    vint = curated / "vintages"
    pit = {e: any(vint.glob(f"*{e}*.parquet")) or (e == "USA" and (vint / "rtdsm_ROUTPUT.parquet").exists())
           for e in economies}
    ki, ki_counts = known_issues(Path(repo) / "config" / "known_issues.toml")
    dims = {"timeliness": _rate(m["timeliness"]), "continuity": _rate(m["continuity"]),
            "validity": _rate(m["validity"]), "accuracy": sum(acc.values()) / len(acc) if acc else None,
            "price_integrity": integ, "point_in_time": sum(pit.values()) / len(pit) if pit else None,
            "known_issues": ki}
    core_dims = {**dims, "timeliness": _rate(core["timeliness"]), "continuity": _rate(core["continuity"]),
                 "validity": _rate(core["validity"])}
    core_fail = core[~(core["timeliness"] & core["continuity"] & core["validity"])]
    as_of = pd.read_parquet(verify / "summary.parquet")["as_of"].max() if (verify / "summary.parquet").exists() else None
    stale_series = m[~m["timeliness"]]
    return {
        "as_of": datetime.now().isoformat(timespec="minutes"),
        "quality": combine(dims), "quality_core": combine(core_dims),
        "core_series": int(len(core)), "core_failing": int(len(core_fail)),
        "core_failing_codes": sorted(core_fail["code"])[:40],
        "dimensions": dims, "dimensions_core": core_dims, "weights": WEIGHTS,
        "accuracy_checks": acc, "price_integrity_by_market": per_market, "point_in_time": pit,
        "known_issues": ki_counts, "macro_series": int(len(m)), "schema_failures": sorted(schema_bad)[:40],
        "stale_by_freq": stale_series["freq"].value_counts().to_dict(),
        "verify_as_of": str(as_of) if as_of is not None else None,
        "note": "Thresholds and weights are this project's proposals, not a published standard.",
    }
