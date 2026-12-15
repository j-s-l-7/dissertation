"""A country scorecard in the format of the published "10 rules" for spotting economies likely to break out
(Ruchir Sharma, The Rise and Fall of Nations, 2016; the rules Breakout Capital says it uses for country
selection), built from the store's open data and tested against later equity returns.

  python -m country_data scorecard

Each country and year gets, per rule, a raw value and a score of +1 (favourable), 0 or -1. The thresholds are
ours, set from the book's qualitative guidance; they are parameters (RULES below), not the firm's. Annual data for
year t is treated as known on 30 June of t+1 (World Bank releases), so the score for year t is dated that day;
monthly market data (REER, equity returns) use values up to that date only.

Rules and the open data behind them:
  growth       real GDP growth above peers (3-year mean vs the median of its group) and accelerating
  people       working-age (15-64) population growth, 5-year CAGR: > 1.5% favourable, < 0.5% unfavourable
  politics     tenure of the chief executive at the scoring date: <= 3 years (fresh mandate) +1, >= 10 years -1
  billionaires no free licensed data on billionaire wealth (the Forbes list is proprietary): left empty
  state        government consumption, % of GDP, 5-year change: rising > 2pp -1, falling > 1pp +1
  geography    trade openness (exports + imports, % of GDP), 5-year change: > +5pp +1, < -5pp -1
  factories    investment (GFCF, % of GDP), 5-year change: > +2pp +1, < -2pp -1 (manufacturing share breaks ties)
  inflation    CPI inflation vs the group median, and its change from the prior 3-year mean
  currency     real effective exchange rate vs its 10-year mean (BIS; cheap < -10% +1, dear > +10% -1),
               and a current-account deficit beyond 3% of GDP counts against
  debt         private credit, % of GDP, 5-year change (BIS where available, else World Bank): > +20pp -1,
               falling +1 (Sharma treats > 40pp in five years as a near-certain slowdown; 20pp is our warning)
  hype         the country's equity index return over the prior 3 years in INR vs the cross-country median:
               top quartile -1 (hyped), bottom quartile +1 (unloved)
Groups for "peers": advanced vs emerging economies (IMF classification as of 2026).

Backtest: for each scoring date, the rank correlation (Spearman) between each rule's score (and the total) and the
country's official equity index return in INR over the next 1, 3 and 5 years; and the mean forward return of the
top third minus the bottom third by total score. Index levels are mostly price indices (DAX and Ibovespa are
total return), so dividends are missing for most markets: the spread across countries is what matters.
"""
from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ADVANCED = {"USA", "GBR", "FRA", "DEU", "CHE", "NLD", "ITA", "IRL", "JPN", "HKG", "AUS", "KOR", "CAN", "SGP", "SWE",
            "ISR", "TWN"}
COUNTRIES = ["USA", "GBR", "FRA", "DEU", "CHE", "NLD", "ITA", "IRL", "JPN", "HKG", "CHN", "AUS", "KOR", "CAN", "BRA",
             "MEX", "IDN", "SGP", "IND", "SWE", "ISR", "ZAF", "SAU", "ARE", "VNM"]
# chief executive: head of government, except where the head of state holds executive power
PRESIDENTIAL = {"USA", "BRA", "MEX", "IDN", "KOR", "ZAF", "CHN", "ARE"}
RULES = ["growth", "people", "politics", "billionaires", "state", "geography", "factories", "inflation", "currency",
         "debt", "hype"]
TITLES = {"growth": "Growth: high and accelerating", "people": "People matter", "politics": "Circle of life",
          "billionaires": "Good and bad billionaires", "state": "Perils of the state",
          "geography": "Geography and trade", "factories": "Factories first", "inflation": "Price of onions",
          "currency": "Cheap currency", "debt": "Love debt, hate debt", "hype": "Hype watch"}
UNITS = {"growth": "pp vs peers (3y mean)", "people": "% a year (5y)", "politics": "years in office",
         "billionaires": "", "state": "pp of GDP (5y change)", "geography": "pp of GDP (5y change)",
         "factories": "pp of GDP (5y change)", "inflation": "pp vs peers", "currency": "% vs 10y mean (REER)",
         "debt": "pp of GDP (5y change)", "hype": "% a year (3y, INR)"}


def out_dir(root: Path) -> Path:
    d = Path(root) / "curated" / "scorecard"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _annual(data, code: str) -> pd.Series:
    if code not in data.codes:
        return pd.Series(dtype=float)
    s = data.series(code).dropna()
    s.index = pd.DatetimeIndex(s.index).year
    return s.groupby(level=0).last()


def _bench_index(data) -> dict[str, str]:
    """First broad equity index per country in the catalogue order."""
    out = {}
    for code, spec in data.catalogue.items():
        if spec.layer == "indices_broad" and spec.country_iso3 in COUNTRIES and spec.country_iso3 not in out:
            out[spec.country_iso3] = code
    return out


def _leaders(root: Path) -> pd.DataFrame:
    p = Path(root) / "curated" / "events" / "leaders.parquet"
    return pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=["country_iso3", "role", "start", "end"])


def tenure(leaders: pd.DataFrame, iso3: str, at: pd.Timestamp) -> float:
    role = "head_of_state" if iso3 in PRESIDENTIAL else "head_of_government"
    l = leaders[(leaders["country_iso3"] == iso3) & (leaders["role"] == role)].copy()
    l["start"] = pd.to_datetime(l["start"], errors="coerce")
    l["end"] = pd.to_datetime(l["end"], errors="coerce")
    cur = l[(l["start"] <= at) & (l["end"].isna() | (l["end"] > at))].sort_values("start")
    if cur.empty:
        return float("nan")
    return (at - cur["start"].iat[-1]).days / 365.25


def _five_year_change(s: pd.Series, y: int) -> float:
    return float(s.get(y, np.nan) - s.get(y - 5, np.nan))


def _cagr(s: pd.Series, y: int, years: int = 5) -> float:
    a, b = s.get(y - years, np.nan), s.get(y, np.nan)
    return float((b / a) ** (1 / years) - 1) * 100 if a and a > 0 and b and b > 0 else float("nan")


def build_panel(root: Path, first_year: int = 1995, last_year: int | None = None) -> pd.DataFrame:
    """Raw rule values per country and year (long table)."""
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    last_year = last_year or date.today().year - 1
    leaders = _leaders(root)
    bench = _bench_index(data)
    rows = []
    gdp = {c: _annual(data, f"{c}.MAC.GDPGR") for c in COUNTRIES}
    cpi = {c: _annual(data, f"{c}.MAC.CPI") for c in COUNTRIES}
    idx = {}
    for c, code in bench.items():
        try:
            s, _ = data.values(code, True)  # INR
            idx[c] = s.dropna()
        except Exception:
            pass
    reer = {}
    for c in COUNTRIES:
        code = f"{c}.EER.REAL_BROAD"
        if code in data.codes:
            reer[c] = data.series(code).dropna()
    for y in range(first_year, last_year + 1):
        as_of = pd.Timestamp(y + 1, 6, 30)
        g3 = {c: gdp[c].loc[y - 2:y].mean() if len(gdp[c].loc[y - 2:y]) == 3 else np.nan for c in COUNTRIES}
        peer_g = {grp: np.nanmedian([g3[c] for c in COUNTRIES if (c in ADVANCED) == grp] or [np.nan]) for grp in (True, False)}
        infl = {c: cpi[c].get(y, np.nan) for c in COUNTRIES}
        peer_i = {grp: np.nanmedian([infl[c] for c in COUNTRIES if (c in ADVANCED) == grp] or [np.nan]) for grp in (True, False)}
        hype = {}
        for c, s in idx.items():
            past = s[s.index <= as_of]
            start = past[past.index <= as_of - pd.DateOffset(years=3)]
            if len(past) and len(start) and past.index[-1] >= as_of - pd.Timedelta(days=10):
                hype[c] = ((past.iat[-1] / start.iat[-1]) ** (1 / 3) - 1) * 100
        hv = pd.Series(hype)
        for c in COUNTRIES:
            peer = c in ADVANCED
            v = {}
            prev3 = gdp[c].loc[y - 5:y - 3].mean() if len(gdp[c].loc[y - 5:y - 3]) == 3 else np.nan
            v["growth"] = g3[c] - peer_g[peer]
            v["growth_accel"] = g3[c] - prev3
            v["people"] = _cagr(_annual(data, f"{c}.MAC.WAPOP"), y)
            v["politics"] = tenure(leaders, c, as_of)
            v["billionaires"] = np.nan
            v["state"] = _five_year_change(_annual(data, f"{c}.MAC.GOVCONS"), y)
            v["geography"] = _five_year_change(_annual(data, f"{c}.MAC.TRADE"), y)
            v["factories"] = _five_year_change(_annual(data, f"{c}.MAC.GFCF"), y)
            v["factories_manuf"] = _five_year_change(_annual(data, f"{c}.MAC.MANUF"), y)
            prev_i = cpi[c].loc[y - 3:y - 1].mean() if len(cpi[c].loc[y - 3:y - 1]) else np.nan
            v["inflation"] = infl[c] - peer_i[peer]
            v["inflation_change"] = infl[c] - prev_i
            if c in reer:
                r = reer[c][reer[c].index <= as_of]
                if len(r) >= 120:
                    v["currency"] = (r.iloc[-12:].mean() / r.iloc[-120:].mean() - 1) * 100
            v.setdefault("currency", np.nan)
            v["current_account"] = _annual(data, f"{c}.MAC.CA").get(y, np.nan)
            bis = data.series(f"{c}.FIN.CREDIT_GDP").dropna() if f"{c}.FIN.CREDIT_GDP" in data.codes else pd.Series(dtype=float)
            if len(bis):
                ann = bis.groupby(pd.DatetimeIndex(bis.index).year).last()
                v["debt"], v["debt_source"] = _five_year_change(ann, y), "BIS"
            if not len(bis) or np.isnan(v.get("debt", np.nan)):
                v["debt"], v["debt_source"] = _five_year_change(_annual(data, f"{c}.MAC.PRIVCREDIT"), y), "World Bank"
            v["hype"] = hv.get(c, np.nan) - hv.median() if len(hv) >= 8 and c in hv else np.nan
            v["hype_q"] = hv.rank(pct=True).get(c, np.nan) if len(hv) >= 8 else np.nan
            rows.append({"iso3": c, "year": y, "as_of": as_of.date(), **v})
    return pd.DataFrame(rows)


def score(panel: pd.DataFrame) -> pd.DataFrame:
    """+1 / 0 / -1 per rule from the raw values (thresholds in the module docstring)."""
    p = panel.copy()
    sgn = lambda cond_pos, cond_neg: np.select([cond_pos, cond_neg], [1, -1], 0).astype(float)
    s = pd.DataFrame({"iso3": p["iso3"], "year": p["year"], "as_of": p["as_of"]})
    s["growth"] = sgn((p["growth"] > 0) & (p["growth_accel"] > 0), (p["growth"] < 0) & (p["growth_accel"] < 0))
    s["people"] = sgn(p["people"] > 1.5, p["people"] < 0.5)
    s["politics"] = sgn(p["politics"] <= 3, p["politics"] >= 10)
    s["billionaires"] = np.nan
    s["state"] = sgn(p["state"] < -1, p["state"] > 2)
    s["geography"] = sgn(p["geography"] > 5, p["geography"] < -5)
    fac = sgn(p["factories"] > 2, p["factories"] < -2)
    s["factories"] = np.where(fac == 0, sgn(p["factories_manuf"] > 1, p["factories_manuf"] < -1), fac)
    s["inflation"] = sgn((p["inflation"] < 0) & (p["inflation_change"] <= 1), (p["inflation"] > 0) & (p["inflation_change"] > 1))
    cur = sgn(p["currency"] < -10, p["currency"] > 10)
    s["currency"] = np.clip(cur - (p["current_account"] < -3).astype(float), -1, 1)
    s["debt"] = sgn(p["debt"] < 0, p["debt"] > 20)
    s["hype"] = sgn(p["hype_q"] <= 0.25, p["hype_q"] >= 0.75)
    # a missing input is a missing score, not a neutral one
    for r, col in [("growth", "growth"), ("people", "people"), ("politics", "politics"), ("state", "state"),
                   ("geography", "geography"), ("factories", "factories"), ("inflation", "inflation"),
                   ("debt", "debt"), ("hype", "hype_q")]:
        s.loc[p[col].isna(), r] = np.nan
    s.loc[p["currency"].isna() & p["current_account"].isna(), "currency"] = np.nan
    s["total"] = s[RULES].sum(axis=1, min_count=1)
    s["rules_scored"] = s[RULES].notna().sum(axis=1)
    return s


def forward_returns(root: Path, scores: pd.DataFrame) -> pd.DataFrame:
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    bench = _bench_index(data)
    out = scores[["iso3", "year", "as_of"]].copy()
    for h in (1, 3, 5):
        out[f"fwd_{h}y"] = np.nan
    for c, code in bench.items():
        try:
            s, _ = data.values(code, True)
        except Exception:
            continue
        s = s.dropna()
        for i in out.index[out["iso3"] == c]:
            t0 = pd.Timestamp(out.at[i, "as_of"])
            a = s[s.index <= t0]
            if not len(a) or a.index[-1] < t0 - pd.Timedelta(days=10):
                continue
            for h in (1, 3, 5):
                t1 = t0 + pd.DateOffset(years=h)
                b = s[s.index <= t1]
                if len(b) and b.index[-1] >= t1 - pd.Timedelta(days=10) and t1 <= s.index[-1]:
                    out.at[i, f"fwd_{h}y"] = ((b.iat[-1] / a.iat[-1]) ** (1 / h) - 1) * 100
    return out


def newey_west_t(x: pd.Series, lags: int) -> float:
    """t-stat of the mean with Newey-West (Bartlett) standard errors: yearly scoring dates with h-year forward
    returns overlap, so plain t-stats overstate significance."""
    x = pd.Series(x).dropna().to_numpy()
    n = len(x)
    if n < 3:
        return float("nan")
    e = x - x.mean()
    v = (e @ e) / n
    for l in range(1, min(lags, n - 1) + 1):
        v += 2 * (1 - l / (lags + 1)) * (e[l:] @ e[:-l]) / n
    return float(x.mean() / math.sqrt(v / n)) if v > 0 else float("nan")


def backtest(scores: pd.DataFrame, fwd: pd.DataFrame) -> pd.DataFrame:
    m = scores.merge(fwd, on=["iso3", "year", "as_of"])
    rows = []
    for rule in [*RULES, "total"]:
        for h in (1, 3, 5):
            col = f"fwd_{h}y"
            ics, spreads = [], []
            for _, g in m.groupby("as_of"):
                g = g.dropna(subset=[rule, col])
                if len(g) < 8 or g[rule].nunique() < 2:
                    continue
                ics.append(g[rule].rank().corr(g[col].rank()))
                if rule == "total":
                    lo, hi = g[rule].quantile(1 / 3), g[rule].quantile(2 / 3)
                    top, bot = g[g[rule] >= hi][col].mean(), g[g[rule] <= lo][col].mean()
                    spreads.append(top - bot)
            if not ics:
                continue
            ic = pd.Series(ics)
            rows.append({"rule": rule, "horizon_years": h, "dates": len(ic), "mean_rank_corr": float(ic.mean()),
                         "t_stat": float(ic.mean() / (ic.std() / math.sqrt(len(ic)))) if len(ic) > 2 and ic.std() > 0 else np.nan,
                         "t_stat_nw": newey_west_t(ic, h - 1) if h > 1 else (float(ic.mean() / (ic.std() / math.sqrt(len(ic)))) if len(ic) > 2 and ic.std() > 0 else np.nan),
                         "share_positive": float((ic > 0).mean()),
                         "top_minus_bottom_third_pct_pa": float(np.mean(spreads)) if spreads else np.nan})
    return pd.DataFrame(rows)


def run(root: Path, log=print) -> dict:
    panel = build_panel(root)
    s = score(panel)
    fwd = forward_returns(root, s)
    bt = backtest(s, fwd)
    d = out_dir(root)
    long = []
    for r in RULES:
        raw = panel[r] if r in panel else np.nan
        long.append(pd.DataFrame({"iso3": s["iso3"], "year": s["year"], "as_of": s["as_of"], "rule": r,
                                  "value": raw, "score": s[r]}))
    pd.concat(long, ignore_index=True).to_parquet(d / "scorecard_long.parquet", index=False)
    s.merge(fwd, on=["iso3", "year", "as_of"]).to_parquet(d / "scorecard.parquet", index=False)
    panel.to_parquet(d / "scorecard_raw.parquet", index=False)
    bt.to_parquet(d / "scorecard_backtest.parquet", index=False)
    latest = s[s["year"] == s["year"].max()].sort_values("total", ascending=False)
    log(f"scorecard: {s['iso3'].nunique()} countries, {s['year'].min()}-{s['year'].max()}; "
        f"latest ({latest['as_of'].iat[0]}): " + ", ".join(f"{r.iso3} {r.total:+.0f}" for r in latest.head(6).itertuples()))
    tot = bt[(bt["rule"] == "total") & (bt["horizon_years"] == 3)]
    if len(tot):
        r = tot.iloc[0]
        log(f"backtest, total score vs next 3y INR return: mean rank correlation {r.mean_rank_corr:+.2f} "
            f"(t {r.t_stat:.1f}; {r.t_stat_nw:.1f} adjusted for overlapping windows; {r.dates} dates); "
            f"top minus bottom third {r.top_minus_bottom_third_pct_pa:+.1f}% a year")
    return {"rows": len(s), "backtest": bt}
