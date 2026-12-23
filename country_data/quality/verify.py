"""Data verification: checks that run as local parallel processes and never call Yahoo (more Yahoo traffic
would only make its throttling worse). One paced external check reads another host (TWSE).

  python -m country_data verify [--workers 6] [--external]

Writes data/curated/verify/:
  prices_<ISO3>.parquet   per company: sanity counts, unit switches, unrecorded splits, adjustment breaks,
                          off-calendar days (judged against that market's own trading week, year by year)
  pairs.parquet           cross-listings: secondary line in the primary's currency, log price ratio stability
  fx.parquet, series.parquet   country series checked against each other (Yahoo vs BIS vs ECB FX; OECD monthly
                          10Y yields vs month-averaged daily yields; BIS policy rate vs daily Selic)
  index_corr.parquet      market median monthly return vs the official index (sanity check, survivor-biased)
  external_twn.parquet    Yahoo vs TWSE daily returns on sampled dates, with a -1/0/+1 day lag test
  summary.parquet         market x check: checked, failed, median difference

Results are reported, not acted on: they do not change quality_flag or the Markets aggregates.
"""
from __future__ import annotations

import math
import random
import re
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import action_path, equity_dir, price_path, read_prices

SPLIT_RATIOS = (2, 3, 4, 5, 10)
UNIT_RATIO = 100.0
UNIT_NEAR = 0.25      # a unit switch on a day the share itself moved up to 25% (no real move is near 100x)
NEAR = 0.02           # within 2% of an exact ratio
REVERT_DAYS = 5
ACTION_WINDOW = 3     # days either side of a dividend or split where the adjustment ratio may step
WEEKDAY_MIN_SHARE = 0.02
MIN_SPLIT_PRICE = 1.0
RAISED = 1e-3         # files without dividend records: the adjustment raises the previous close by more than 0.1%
MAX_RAISED = 1        # one such step can be a capital reduction (common in Taiwan); two or more are an error


def verify_dir(root: Path) -> Path:
    return Path(root) / "curated" / "verify"


# ---------------------------------------------------------------- 1. local price checks

def _reverts(v: np.ndarray, i: int) -> bool:
    """Does the price come back to within 20% of v[i] (the price before the jump) within REVERT_DAYS?"""
    after = v[i + 2:i + 2 + REVERT_DAYS]
    return bool(len(after) and np.any(np.abs(after / v[i] - 1) < 0.2))


def is_unit(k: float) -> bool:
    """Is a k-fold step a change of unit (pence for pounds, cents for rand, agorot for shekels)?"""
    return 1 - UNIT_NEAR < k / UNIT_RATIO < 1 / (1 - UNIT_NEAR)


def lasting_jump(v: np.ndarray, i: int) -> str | None:
    """'unit', 'split' or None for the move from v[i] to v[i+1]: a step that holds, near 100x or a split ratio."""
    r = v[i + 1] / v[i]
    k = r if r >= 1 else 1 / r
    if k <= 1.9 or _reverts(v, i):
        return None
    before = v[max(0, i - REVERT_DAYS):i]  # this move undoes a jump of the last few days: a spike's return leg
    if len(before) and np.any(np.abs(v[i + 1] / before - 1) < 0.2):
        return None
    if is_unit(k):
        return "unit"
    if min(v[i], v[i + 1]) >= MIN_SPLIT_PRICE and any(abs(k / s - 1) < NEAR for s in SPLIT_RATIOS):
        return "split"  # below 1 unit of currency a one-tick move is often exactly 2x (0.01 -> 0.02)
    return None


def jump_kinds(close: np.ndarray, days: np.ndarray | None = None, cleared: set[str] | None = None) -> tuple[int, int]:
    """(unit switches, unrecorded splits): non-reverting daily close ratios near 100x / 1/100, or near a common
    split ratio. Yahoo's Close is already split-adjusted, so an exact 2x/3x/... step that holds means a split
    Yahoo did not adjust, and a 100x step means a pence/pounds (cents/rand, agorot/shekel) unit switch.
    cleared: days whose jump country_data/quality/jumps.py judged a real move or a single price tick; not counted."""
    ok = close > 0
    v = close[ok]
    if len(v) < 3:
        return 0, 0
    r = v[1:] / v[:-1]
    at = np.where((r > 1.9) | (r < 1 / 1.9))[0]
    if cleared:
        d = days[ok]
        at = [i for i in at if d[i + 1] not in cleared]
    kinds = [lasting_jump(v, i) for i in at]
    return kinds.count("unit"), kinds.count("split")


def adjustment_breaks(p: pd.DataFrame, actions: pd.DataFrame | None) -> int:
    """Days where adj_close/close steps although no dividend or split is within ACTION_WINDOW days. Exchange files
    come without dividend records (actions is None), so there most steps cannot be judged; counted instead are the
    steps no dividend can cause: the adjustment raises the previous close, by less than a share consolidation would."""
    q = p[(p["close"] > 0) & (p["adj_close"] > 0)]
    if len(q) < 3:
        return 0
    lr = np.log(q["adj_close"].to_numpy() / q["close"].to_numpy())
    step = np.abs(np.diff(lr)) > 1e-4
    dates = pd.to_datetime(q["date"]).to_numpy()[1:]
    if not step.any():
        return 0
    if actions is None:
        up = np.exp(-np.diff(lr))
        return int(((up > 1 + RAISED) & ~np.any([np.abs(up / s - 1) < NEAR for s in SPLIT_RATIOS], axis=0)).sum())
    if actions.empty:
        return int(step.sum())
    ad = pd.to_datetime(actions["date"]).to_numpy()
    win = np.timedelta64(ACTION_WINDOW, "D")
    n = 0
    for d in dates[step]:
        if not np.any(np.abs(ad - d) <= win):
            n += 1
    return n


def _weekday_counts(all_dates: pd.Series) -> pd.Series:
    """How many rows fall on each (year, weekday)."""
    d = pd.to_datetime(all_dates)
    return pd.Series(1, index=pd.MultiIndex.from_arrays([d.dt.year, d.dt.weekday], names=["y", "w"])).groupby(level=[0, 1]).sum()


def _trading_week(counts: pd.Series) -> dict[int, set[int]]:
    share = counts / counts.groupby(level="y").transform("sum")
    out: dict[int, set[int]] = {}
    for (y, w), s in share.items():
        if s >= WEEKDAY_MIN_SHARE:
            out.setdefault(int(y), set()).add(int(w))
    return out


def trading_weekdays(all_dates: pd.Series) -> dict[int, set[int]]:
    """Per year, the weekdays a market actually trades (share >= 2% of that year's rows). Markets change their
    week (Saudi Sun-Thu; the UAE and Israel moved to Mon-Fri), so this is learned from the data, not assumed."""
    return _trading_week(_weekday_counts(all_dates))


def price_checks(p: pd.DataFrame, actions: pd.DataFrame | None, week: dict[int, set[int]],
                 cleared: set[str] | None = None) -> dict:
    d = pd.to_datetime(p["date"])
    o, h, lo, c = (pd.to_numeric(p[k], errors="coerce") for k in ("open", "high", "low", "close"))
    tol = 1e-6
    bad_ohlc = ((lo > np.fmin(o, c) * (1 + tol)) | (h < np.fmax(o, c) * (1 - tol))).fillna(False)
    gaps = d.sort_values().diff().dt.days.dropna()
    off = 0
    if week:
        first = min(week)
        open_ = np.ones((max(week) - first + 1, 7), dtype=bool)  # year x weekday: does the market trade then?
        for y, days in week.items():
            open_[y - first] = [w in days for w in range(7)]
        y, w = d.dt.year.to_numpy() - first, d.dt.weekday.to_numpy()
        known = (y >= 0) & (y < len(open_))
        off = int((~open_[y[known], w[known]]).sum())
    # splits and unit switches are looked for in the adjusted close, the series returns are computed from: Yahoo's
    # close is already split-adjusted, but exchange files (India's bhavcopies) keep the raw close and carry the
    # adjustment in adj_close, so a split there is expected in close and wrong only if adj_close still has it
    adj = pd.to_numeric(p["adj_close"], errors="coerce") if "adj_close" in p else c
    units, splits = jump_kinds(adj.fillna(c).to_numpy(dtype=float),
                               p["date"].astype(str).str[:10].to_numpy() if cleared else None, cleared)
    out = {
        "rows": int(len(p)), "duplicate_dates": int(d.duplicated().sum()), "ohlc_inconsistent": int(bad_ohlc.sum()),
        "non_positive": int((c <= 0).sum()), "negative_volume": int((pd.to_numeric(p["volume"], errors="coerce") < 0).sum()),
        "max_gap_days": int(gaps.max()) if len(gaps) else 0, "off_calendar_days": int(off),
        "unit_switches": units, "unrecorded_splits": splits, "adjustment_breaks": adjustment_breaks(p, actions),
    }
    out["failed"] = bool(out["duplicate_dates"] or out["non_positive"] or out["negative_volume"] or units or splits
                         or out["adjustment_breaks"] > (MAX_RAISED if actions is None else 5))
    # a warning, not a failure: on LSE and HKEX the official close is often outside the traded high-low
    # (closing auction / computed closing price), which is a vendor convention rather than a broken history
    out["ohlc_warning"] = bool(out["ohlc_inconsistent"] > 0.01 * len(p))
    return out


def cleared_days(root: Path, iso3: str) -> dict[str, set[str]]:
    """Per company, the days whose jump was judged a real move or trade, or a few price ticks (curated/verify/jumps.parquet)."""
    f = verify_dir(root) / "jumps.parquet"
    if not f.exists():
        return {}
    j = pd.read_parquet(f, columns=["iso3", "symbol", "date", "verdict"], filters=[("iso3", "==", iso3)])
    return j[j["verdict"].isin(["real", "tick", "thin"])].groupby("symbol")["date"].agg(set).to_dict()


CHUNK = 250  # companies per job, so that one large market does not keep a single worker busy


def _dates_job(args) -> tuple[str, pd.Series]:
    root, iso3, symbols = args
    parts = [read_prices(root, iso3, s, ["date"])["date"] for s in symbols]
    return iso3, _weekday_counts(pd.concat(parts, ignore_index=True))


def _checks_job(args) -> list[dict]:
    root, iso3, symbols, week = args
    cleared, rows = cleared_days(root, iso3), []
    for s in symbols:
        p, ap = read_prices(root, iso3, s), action_path(root, iso3, s)
        if len(p):
            rows.append({"symbol": s, "iso3": iso3, **price_checks(p, pd.read_parquet(ap) if ap.exists() else None, week, cleared.get(s))})
    return rows


def market_checks(root: Path, u: pd.DataFrame, ex: ProcessPoolExecutor) -> dict[str, pd.DataFrame]:
    """price_checks for every company with a price file, written per market as prices_<ISO3>.parquet."""
    jobs = []
    for iso3, g in u.groupby("iso3"):
        syms = [s for s in g["symbol"] if price_path(root, iso3, s).exists()]
        jobs += [(str(root), iso3, syms[i:i + CHUNK]) for i in range(0, len(syms), CHUNK)]
    counts: dict[str, pd.Series] = {}
    for iso3, c in ex.map(_dates_job, jobs):
        counts[iso3] = counts[iso3].add(c, fill_value=0) if iso3 in counts else c
    week = {iso3: _trading_week(c) for iso3, c in counts.items()}
    rows: dict[str, list] = {}
    for (_, iso3, _), r in zip(jobs, ex.map(_checks_job, [(*j, week[j[1]]) for j in jobs])):
        rows.setdefault(iso3, []).extend(r)
    out = {iso3: pd.DataFrame(r) for iso3, r in rows.items() if r}
    for iso3, t in out.items():
        t.to_parquet(verify_dir(root) / f"prices_{iso3}.parquet", index=False)
    return out


# ---------------------------------------------------------------- 2. cross-listing pairs

def pair_stats(sec_usd: pd.Series, prim_usd: pd.Series) -> dict:
    """Log price ratio of a cross-listing to its primary, both in USD, on common dates. Depositary receipts can
    represent several shares, so the level is free; the ratio should be stable. Breaks = days more than 50% off
    the rolling 21-day median ratio."""
    both = pd.concat([sec_usd.rename("s"), prim_usd.rename("p")], axis=1, join="inner").dropna()
    both = both[(both["s"] > 0) & (both["p"] > 0)]
    if len(both) < 40:
        return {"common_days": int(len(both))}
    lr = np.log(both["s"] / both["p"])
    med = lr.rolling(21, min_periods=10).median()
    breaks = int(((lr - med).abs() > math.log(1.5)).sum())
    mad = float((lr - lr.median()).abs().median())
    recent = lr[lr.index > lr.index[-1] - pd.Timedelta(days=365)]
    mad_1y = float((recent - recent.median()).abs().median()) if len(recent) > 20 else float("nan")
    return {"common_days": int(len(both)), "ratio_median": float(math.exp(lr.median())), "log_ratio_mad": mad,
            # last year off by >10%: a wrong pairing, or a unit/FX error now
            "failed": bool(mad_1y > 0.1) if not math.isnan(mad_1y) else False,
            # only the long history disagrees: usually one line never adjusted for a split or ratio change
            "history_differs": bool(mad > 0.1 and not (mad_1y > 0.1)),
            "log_ratio_mad_1y": mad_1y,
            "breaks": breaks}


def _pairs(args) -> pd.DataFrame:
    root, pairs = args
    from country_data.core.viewdata import Data
    data = Data(Path(root))

    def usd_close(iso3: str, sym: str, ccy: str) -> pd.Series | None:
        f = price_path(root, iso3, sym)
        if not f.exists():
            return None
        p = read_prices(root, iso3, sym, ["date", "close"])
        s = pd.Series(p["close"].to_numpy(dtype=float), index=pd.to_datetime(p["date"]).astype("datetime64[ns]"))
        if ccy == "USD":
            return s
        fx = data.per_usd(ccy, iso3)
        if fx is None:
            return None
        al = pd.merge_asof(s.rename("v").to_frame(), fx.rename("fx").to_frame(), left_index=True, right_index=True,
                           direction="backward", tolerance=pd.Timedelta(days=7))
        return (al["v"] / al["fx"]).dropna()

    rows = []
    for r in pairs.itertuples(index=False):
        a = usd_close(r.iso3, r.symbol, r.currency)
        b = usd_close(r.p_iso3, r.primary_symbol, r.p_currency)
        st = pair_stats(a, b) if a is not None and b is not None else {"common_days": 0}
        rows.append({"symbol": r.symbol, "iso3": r.iso3, "primary_symbol": r.primary_symbol, "p_iso3": r.p_iso3,
                     "listing_rule": r.listing_rule, **st})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 3. country series against each other

def compare(a: pd.Series, b: pd.Series, relative: bool) -> dict:
    both = pd.concat([a.rename("a"), b.rename("b")], axis=1, join="inner").dropna()
    if both.empty:
        return {"common": 0}
    diff = (both["a"] / both["b"] - 1) if relative else (both["a"] - both["b"])
    worst = diff.abs().sort_values(ascending=False).head(3)
    return {"common": int(len(both)), "first": str(both.index.min().date()), "median_abs_diff": float(diff.abs().median()),
            "p99_abs_diff": float(diff.abs().quantile(0.99)), "worst": "; ".join(f"{d.date()} {v:+.4g}" for d, v in worst.items())}


def series_checks(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    cat = data.catalogue

    def ser(code: str) -> pd.Series | None:
        if code not in data.codes:
            return None
        s = data.series(code)
        s.index = pd.DatetimeIndex(s.index).as_unit("ns")
        return s

    def per_usd_from(layer: str, ccy: str) -> pd.Series | None:
        for s in cat.values():
            if s.layer != layer or s.code not in data.codes:
                continue
            m = re.match(r"([A-Z]{3}) per ([A-Z]{3})", s.unit)
            if not m:
                continue
            if m.groups() == (ccy, "USD"):
                return ser(s.code)
            if m.groups() == ("USD", ccy):
                return 1 / ser(s.code)
        return None

    fx_rows = []
    usd_per_eur_ecb = ser("USA.FXO.USDEUR")
    for ccy in sorted({re.match(r"([A-Z]{3}) per", s.unit).group(1) for s in cat.values()
                       if s.layer == "fx_bis" and re.match(r"([A-Z]{3}) per USD", s.unit)}):
        bis = per_usd_from("fx_bis", ccy)
        yahoo = per_usd_from("fx", ccy)
        if bis is not None and yahoo is not None:
            fx_rows.append({"currency": ccy, "pair": "Yahoo vs BIS", **compare(yahoo, bis, relative=True)})
        ecb = None
        for s in cat.values():  # ECB: CCY per EUR -> CCY per USD with the ECB's own USD per EUR
            if s.layer == "fx_official" and s.unit == f"{ccy} per EUR" and s.code in data.codes and usd_per_eur_ecb is not None:
                ecb = ser(s.code) / usd_per_eur_ecb
        if ccy == "EUR" and usd_per_eur_ecb is not None:
            ecb = 1 / usd_per_eur_ecb
        if bis is not None and ecb is not None:
            fx_rows.append({"currency": ccy, "pair": "ECB vs BIS", **compare(ecb.dropna(), bis, relative=True)})

    ser_rows = []
    for iso3, daily in (("JPN", "JPN.YLD.10Y_D"), ("CAN", "CAN.YLD.10Y_D"), ("EMU", "EMU.YLD.10Y_AAA")):
        m, d = ser(f"{iso3}.YLD.10Y"), ser(daily)
        if m is not None and d is not None:
            avg = d.groupby(d.index.to_period("M")).mean()
            avg.index = avg.index.to_timestamp(how="end").normalize().as_unit("ns")
            ser_rows.append({"check": f"{iso3} OECD monthly 10Y vs month-average of {daily} (pp)", **compare(m, avg, relative=False)})
    pol, selic = ser("BRA.RATE.POLICY"), ser("BRA.RATE.SELIC_D")
    if pol is not None and selic is not None:
        me = selic.groupby(selic.index.to_period("M")).last()
        me.index = me.index.to_timestamp(how="end").normalize().as_unit("ns")
        ser_rows.append({"check": "BRA BIS policy rate vs BCB Selic target at month end (pp)", **compare(pol, me, relative=False)})
    return pd.DataFrame(fx_rows), pd.DataFrame(ser_rows)


def index_correlation(root: Path) -> pd.DataFrame:
    """Median monthly company return per market vs the market's first broad index, over the last 10 years."""
    from country_data.core.catalogue import load_series
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    idx = {}
    for s in load_series():
        if s.layer == "indices_broad" and s.country_iso3 not in idx and s.code in data.codes:
            idx[s.country_iso3] = s.code
    cls = pd.read_parquet(equity_dir(root) / "classification.parquet")
    ok = set(cls[(cls.listing_type == "primary") & (cls.security_type == "Common")]["symbol"])
    rows = []
    for f in sorted((equity_dir(root) / "monthly").glob("*.parquet")):
        iso3 = f.stem
        if iso3 not in idx:
            continue
        m = pd.read_parquet(f, columns=["symbol", "month", "ret_local"])
        med = m[m["symbol"].isin(ok)].groupby("month")["ret_local"].median()
        med.index = pd.DatetimeIndex(med.index).as_unit("ns")
        ix = data.series(idx[iso3])
        ix.index = pd.DatetimeIndex(ix.index).as_unit("ns")
        ixm = ix.groupby(ix.index.to_period("M")).last().pct_change()
        ixm.index = ixm.index.to_timestamp(how="end").normalize().as_unit("ns")
        both = pd.concat([med.rename("m"), ixm.rename("i")], axis=1, join="inner").dropna()
        both = both[both.index > both.index.max() - pd.DateOffset(years=10)]
        both = both[both.index < both.index.max()]  # the month in progress is partial
        rows.append({"iso3": iso3, "index": idx[iso3], "months": int(len(both)),
                     "correlation": float(both["m"].corr(both["i"])) if len(both) > 12 else float("nan")})
    return pd.DataFrame(rows)


def oecd_index_checks(root: Path) -> pd.DataFrame:
    """OECD monthly share prices (second source) vs each Yahoo broad index of the same market: correlation of monthly
    log returns against the index's monthly average and month-end close; the best index and basis is reported. OECD
    series are monthly averages except Canada before 2000 (known issue can-oecd-share-basis)."""
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    cat = data.catalogue
    rows = []
    for o in (s for s in cat.values() if s.layer == "indices_monthly" and s.source == "oecd" and s.code in data.codes):
        ro = np.log(data.series(o.code)).diff().dropna()
        ro.index = pd.DatetimeIndex(ro.index).as_unit("ns")
        best = None
        for y in (s for s in cat.values() if s.layer == "indices_broad" and s.country_iso3 == o.country_iso3
                  and s.code in data.codes):
            d = data.series(y.code)
            d = d[d > 0]
            d.index = pd.DatetimeIndex(d.index).as_unit("ns")
            for basis, m in (("monthly average", d.resample("ME").mean()), ("month end", d.resample("ME").last())):
                r = np.log(m).diff().dropna()
                r = r[r.index < r.index.max()]  # the month in progress is partial
                j = ro.index.intersection(r.index)
                if len(j) >= 36:
                    c = float(np.corrcoef(ro[j], r[j])[0, 1])
                    if best is None or c > best["correlation"]:
                        best = {"index": y.code, "basis": basis, "months": int(len(j)),
                                "first": str(j.min().date()), "correlation": c}
        rows.append({"iso3": o.country_iso3, "oecd": o.code, **(best or {"index": "", "basis": "", "months": 0,
                                                                       "first": "", "correlation": float("nan")})})
    return pd.DataFrame(rows, columns=["iso3", "oecd", "index", "basis", "months", "first", "correlation"])


def exchange_index_checks(root: Path) -> pd.DataFrame:
    """Each exchange's own index (source exchidx) vs Yahoo's broad indices of the same market, daily: the share of
    exchange-index returns matched within 0.1% by Yahoo's on the same day (lag 0) and on the day before/after."""
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    cat = data.catalogue
    rows = []
    for o in (s for s in cat.values() if s.layer == "indices_broad" and s.source == "exchidx" and s.code in data.codes):
        ex = data.series(o.code)
        ex.index = pd.DatetimeIndex(ex.index).as_unit("ns")
        rex = ex.pct_change().dropna()
        for y in (s for s in cat.values() if s.layer == "indices_broad" and s.source == "yahoo"
                  and s.country_iso3 == o.country_iso3 and s.code in data.codes):
            ys = data.series(y.code)
            ys = ys[ys > 0]
            ys.index = pd.DatetimeIndex(ys.index).as_unit("ns")
            j = ex.index.intersection(ys.index)  # returns over days both sources have
            a, b = ex[j].pct_change().dropna(), ys[j].pct_change().dropna()
            res = {"compared": int(len(a)), "first": str(j.min().date()) if len(j) else ""}
            for name, sh in (("lag0", 0), ("lag_minus1", 1), ("lag_plus1", -1)):
                res[f"match_{name}"] = float((abs(a - b.shift(sh).reindex(a.index)) < 0.001).mean()) if len(a) else float("nan")
            rows.append({"iso3": o.country_iso3, "exchange": o.code, "yahoo": y.code, **res})
        if not rows or rows[-1]["exchange"] != o.code:
            rows.append({"iso3": o.country_iso3, "exchange": o.code, "yahoo": "", "compared": int(len(rex)), "first": "",
                         "match_lag0": float("nan"), "match_lag_minus1": float("nan"), "match_lag_plus1": float("nan")})
    # columns named so that a store without exchange indices yet gives an empty table, not one without columns
    return pd.DataFrame(rows, columns=["iso3", "exchange", "yahoo", "compared", "first", "match_lag0", "match_lag_minus1",
                                       "match_lag_plus1"])


IMF_SHARE_BASIS = {"IMF.SHARE_EOP": "month end", "IMF.SHARE_AVG": "monthly average"}


def imf_index_checks(root: Path) -> pd.DataFrame:
    """IMF share price indices (second source) vs each Yahoo broad index of the same market, like with like: the
    end-of-month series against Yahoo month-end closes, the monthly-average series against the mean of Yahoo's daily
    closes. Correlation of monthly log returns over all common months; the best-matching Yahoo index is reported."""
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    cat = data.catalogue
    rows = []
    for o in (s for s in cat.values() if s.layer == "indices_monthly" and s.source == "imfsdmx" and s.code in data.codes):
        basis = next(b for suffix, b in IMF_SHARE_BASIS.items() if o.code.endswith(suffix))
        ro = np.log(data.series(o.code).where(lambda v: v > 0)).diff().dropna()
        ro.index = pd.DatetimeIndex(ro.index).as_unit("ns").to_period("M")
        best = None
        for y in (s for s in cat.values() if s.layer == "indices_broad" and s.country_iso3 == o.country_iso3
                  and s.code in data.codes):
            d = data.series(y.code)
            d = d[d > 0]
            d.index = pd.DatetimeIndex(d.index).as_unit("ns")
            m = d.resample("ME").last() if basis == "month end" else d.resample("ME").mean()
            r = np.log(m).diff().dropna()
            r = r[r.index < r.index.max()]  # the month in progress is partial
            r.index = r.index.to_period("M")
            j = ro.index.intersection(r.index)
            if len(j) >= 36:
                c = float(np.corrcoef(ro[j], r[j])[0, 1])
                if best is None or c > best["correlation"]:
                    best = {"index": y.code, "months": int(len(j)), "first": str(j.min()), "last": str(j.max()),
                            "correlation": c}
        rows.append({"iso3": o.country_iso3, "imf": o.code, "basis": basis,
                     **(best or {"index": "", "months": 0, "first": "", "last": "", "correlation": float("nan")})})
    return pd.DataFrame(rows, columns=["iso3", "imf", "basis", "index", "months", "first", "last", "correlation"])


IMF_BIS_PAIRS = {  # IMF suffix -> (BIS suffix, what is compared); both monthly, in percent
    "IMF.RATE_POLICY": ("RATE.POLICY", "policy rate (pp)"),
    "IMF.CPI_YOY": ("CPI.M_YOY", "consumer price inflation, year on year (pp)"),
}


def imf_bis_checks(root: Path) -> pd.DataFrame:
    """IMF SDMX series vs the BIS series of the same concept, per economy: absolute differences on common months and
    the share of months within 0.25 pp (policy rates can differ by month-end vs average and by which rate a central
    bank reports)."""
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    rows = []
    for code in sorted(c for c in data.codes if c.split(".", 1)[1] in IMF_BIS_PAIRS):
        x, suffix = code.split(".", 1)
        bis_suffix, what = IMF_BIS_PAIRS[suffix]
        if f"{x}.{bis_suffix}" not in data.codes:
            continue
        a, b = data.series(code), data.series(f"{x}.{bis_suffix}")
        a.index, b.index = pd.DatetimeIndex(a.index).as_unit("ns"), pd.DatetimeIndex(b.index).as_unit("ns")
        j = a.index.intersection(b.index)
        if len(j) < 12:
            continue
        d = (a[j] - b[j]).abs()
        rows.append({"iso3": x, "check": f"IMF vs BIS {what}", "months": int(len(j)), "first": str(j.min().date()),
                     "median_abs_diff": float(d.median()), "p95_abs_diff": float(d.quantile(0.95)),
                     "share_within_025": float((d <= 0.25).mean())})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 5. external: TWSE all-stock daily files

TWSE_URL = "https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={d}&type=ALLBUT0999"


def parse_twse(j: dict) -> dict[str, float]:
    """Code -> close from an MI_INDEX response (the stock table is found by its column names)."""
    tables = j.get("tables") or [{"fields": j.get(k), "data": j.get("data" + k[6:])} for k in j if k.startswith("fields")]
    for t in tables:
        fields = t.get("fields") or []
        if "證券代號" in fields and "收盤價" in fields:
            ci, pi = fields.index("證券代號"), fields.index("收盤價")
            out = {}
            for row in t.get("data") or []:
                try:
                    out[str(row[ci]).strip()] = float(str(row[pi]).replace(",", ""))
                except ValueError:
                    continue  # "--" when a stock did not trade
            return out
    return {}


def match_returns(yahoo: pd.DataFrame, exch: pd.DataFrame, tol: float = 0.005) -> dict:
    """yahoo/exch: rows (symbol, date, ret). Share of exchange returns matched within `tol` by the Yahoo return on
    the same day (lag 0) and on the previous/next Yahoo trading day (lag -1/+1): a shifted calendar shows up as
    the best match at a non-zero lag."""
    y = yahoo.sort_values(["symbol", "date"]).copy()
    y["prev"] = y.groupby("symbol")["ret"].shift(1)
    y["next"] = y.groupby("symbol")["ret"].shift(-1)
    m = exch.merge(y, on=["symbol", "date"], suffixes=("_x", ""))
    out = {"compared": int(len(m))}
    for name, col in (("lag0", "ret"), ("lag_minus1", "prev"), ("lag_plus1", "next")):
        out[f"match_{name}"] = float((abs(m["ret_x"] - m[col]) < tol).mean()) if len(m) else float("nan")
    return out


def near_actions(dates: pd.Series, actions: pd.Series, days: int = 1) -> np.ndarray:
    """True where a date is within `days` of any action date (sorted search, not a row loop)."""
    a = np.sort(pd.to_datetime(actions).to_numpy(dtype="datetime64[ns]"))
    d = pd.to_datetime(dates).to_numpy(dtype="datetime64[ns]")
    if not len(a):
        return np.zeros(len(d), dtype=bool)
    i = np.searchsorted(a, d)
    lo = np.abs(d - a[np.clip(i - 1, 0, len(a) - 1)])
    hi = np.abs(a[np.clip(i, 0, len(a) - 1)] - d)
    return np.minimum(lo, hi) <= np.timedelta64(days, "D")


def external_twn(root: Path, n_pairs: int = 200, seed: int = 7, log=print) -> pd.DataFrame:
    """Yahoo vs TWSE daily returns on consecutive cached TWSE trading days (exchange/TWN/daily, written by
    `exchange twse`). Reads files only: the backfill is the one TWSE client."""
    from country_data.equity.exchanges import exchange_dir
    files = sorted((exchange_dir(root, "TWN") / "daily").glob("*.parquet"))
    days = [(f, pd.read_parquet(f, columns=["code", "close"])) for f in files]
    days = [(pd.Timestamp(f.stem), df) for f, df in days if len(df)]
    if len(days) < 2:
        return pd.DataFrame()
    pairs = list(zip(days[:-1], days[1:]))
    random.Random(seed).shuffle(pairs)
    ex_rows = []
    for (d0, a), (d1, b) in pairs[:n_pairs]:
        m = a.merge(b, on="code", suffixes=("_0", "_1")).dropna()
        m = m[m["close_0"] > 0]
        ex_rows.append(pd.DataFrame({"symbol": m["code"] + ".TW", "date": d1, "ret": m["close_1"] / m["close_0"] - 1}))
    ex = pd.concat(ex_rows, ignore_index=True)
    y_rows = []
    for sym in sorted(set(ex["symbol"])):
        f = price_path(root, "TWN", sym)
        if not f.exists():
            continue
        p = read_prices(root, "TWN", sym, ["date", "close"])
        p["date"] = pd.to_datetime(p["date"]).astype("datetime64[ns]")
        p = p.sort_values("date")
        p["ret"] = p["close"].pct_change()
        ap = action_path(root, "TWN", sym)
        if ap.exists():  # leave out days next to dividends and splits (raw exchange prices drop there)
            p = p[~near_actions(p["date"], pd.read_parquet(ap)["date"])]
        y_rows.append(p.assign(symbol=sym)[["symbol", "date", "ret"]])
    if not y_rows:
        return pd.DataFrame()
    res = match_returns(pd.concat(y_rows), ex.assign(date=pd.to_datetime(ex["date"]).astype("datetime64[ns]")))
    out = pd.DataFrame([{"market": "TWN", "source": "TWSE MI_INDEX (cached days)", "day_pairs": min(n_pairs, len(pairs)), **res}])
    out.to_parquet(verify_dir(root) / "external_twn.parquet", index=False)
    return out


def external_usa_nasdaq(root: Path, n_symbols: int = 400, seed: int = 7, log=print) -> pd.DataFrame:
    """Yahoo vs Nasdaq's quote API daily returns for a sample of US symbols (raw files from `eod download nasdaq`;
    reads files only). Days next to dividends and splits are left out, as in the TWSE check."""
    from country_data.equity.exchange_eod import nasdaq_table
    p = equity_dir(root) / "exchange" / "USA" / "nasdaq_daily.parquet"
    nq = pd.read_parquet(p) if p.exists() else nasdaq_table(root)
    if nq.empty:
        return pd.DataFrame()
    syms = sorted(set(nq["symbol"]))
    random.Random(seed).shuffle(syms)
    ex_rows, y_rows = [], []
    for sym in syms[:n_symbols]:
        f = price_path(root, "USA", sym)
        if not f.exists():
            continue
        n = nq[nq["symbol"] == sym].sort_values("date")
        n = n[n["close"] > 0]
        ex_rows.append(pd.DataFrame({"symbol": sym, "date": pd.to_datetime(n["date"]).astype("datetime64[ns]"),
                                     "ret": n["close"].pct_change()}).dropna())
        y = read_prices(root, "USA", sym, ["date", "close"])
        y["date"] = pd.to_datetime(y["date"]).astype("datetime64[ns]")
        y = y.sort_values("date")
        y["ret"] = y["close"].pct_change()
        ap = action_path(root, "USA", sym)
        if ap.exists():
            y = y[~near_actions(y["date"], pd.read_parquet(ap)["date"])]
        y_rows.append(y.assign(symbol=sym)[["symbol", "date", "ret"]])
    if not ex_rows or not y_rows:
        return pd.DataFrame()
    res = match_returns(pd.concat(y_rows), pd.concat(ex_rows))
    out = pd.DataFrame([{"market": "USA", "source": "Nasdaq quote API (stored files)", "symbols": len(ex_rows), **res}])
    out.to_parquet(verify_dir(root) / "external_usa_nasdaq.parquet", index=False)
    return out


# ---------------------------------------------------------------- run

def companies(root: Path) -> pd.DataFrame:
    """Every company with stored prices: symbol, iso3 and (for Yahoo's) currency."""
    u = pd.read_parquet(equity_dir(root) / "company.parquet")
    # every company table with stored prices, not only the Yahoo universe: India (Scraper lake and NSE 1994-2010),
    # exchange-file delisted companies and exchanges' own end-of-day files
    extra = [pd.read_parquet(p, columns=["symbol", "iso3"]) for p in
             (equity_dir(root) / f for f in ("india_companies.parquet", "exchange_companies.parquet", "eod_companies.parquet"))
             if p.exists()]
    if extra:
        u = pd.concat([u[["symbol", "iso3", "currency"]], *extra], ignore_index=True).drop_duplicates(["iso3", "symbol"])
    return u


def check_prices(root: Path, workers: int = 6, log=print) -> pd.DataFrame:
    """Only the per-company price checks (the prices_<ISO3> tables), after every equity build."""
    verify_dir(root).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        out = pd.concat(market_checks(Path(root), companies(root), ex).values(), ignore_index=True)
    log(f"price checks: {len(out):,} companies, {int(out['failed'].sum()):,} failed")
    return out


def run(root: Path, workers: int = 6, external: bool = False, log=print) -> pd.DataFrame:
    root = Path(root)
    verify_dir(root).mkdir(parents=True, exist_ok=True)
    u = companies(root)
    cls = pd.read_parquet(equity_dir(root) / "classification.parquet")
    summary = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        checked = market_checks(root, u, ex)
        c = cls.merge(u[["symbol", "currency"]].dropna(subset=["currency"]).drop_duplicates("symbol"), on="symbol")
        sec = c[(c["listing_type"] == "secondary") & c["primary_symbol"].notna()]
        prim = c.set_index("symbol")[["iso3", "currency"]].rename(columns={"iso3": "p_iso3", "currency": "p_currency"})
        sec = sec.join(prim, on="primary_symbol").dropna(subset=["p_iso3"])
        chunks = [sec.iloc[i::workers] for i in range(workers)]
        pair_jobs = [ex.submit(_pairs, (str(root), ch)) for ch in chunks if len(ch)]
        for iso3, r in checked.items():
            if len(r):
                summary.append({"iso3": iso3, "check": "prices: sanity, unit switches, unadjusted splits, adjustment",
                                "checked": len(r), "failed": int(r["failed"].sum()), "median_diff": float("nan")})
                summary.append({"iso3": iso3, "check": "prices: close outside high-low on >1% of days (warning)",
                                "checked": len(r), "failed": int(r["ohlc_warning"].sum()), "median_diff": float("nan")})
                log(f"{iso3}: {len(r)} price files, {int(r['failed'].sum())} failed")
        pairs = pd.concat([f.result() for f in pair_jobs], ignore_index=True) if pair_jobs else pd.DataFrame()
    if len(pairs):
        pairs.to_parquet(verify_dir(root) / "pairs.parquet", index=False)
        ok = pairs.dropna(subset=["log_ratio_mad"]) if "log_ratio_mad" in pairs else pairs.iloc[0:0]
        for iso3, g in ok.groupby("iso3"):
            summary.append({"iso3": iso3, "check": "cross-listing vs primary, last year (wrong match / unit / FX)", "checked": len(g),
                            "failed": int(g["failed"].fillna(False).astype(bool).sum()), "median_diff": float(g["log_ratio_mad_1y"].median())})
            summary.append({"iso3": iso3, "check": "cross-listing vs primary, full history (split not adjusted on one line)",
                            "checked": len(g), "failed": int(g["history_differs"].fillna(False).astype(bool).sum()),
                            "median_diff": float(g["log_ratio_mad"].median())})
        log(f"pairs: {len(ok)} compared, {int(ok['failed'].fillna(False).astype(bool).sum()) if len(ok) else 0} unstable")
    fx, ser = series_checks(root)
    fx.to_parquet(verify_dir(root) / "fx.parquet", index=False)
    ser.to_parquet(verify_dir(root) / "series.parquet", index=False)
    for r in fx.itertuples(index=False):
        summary.append({"iso3": r.currency, "check": f"FX {r.pair}", "checked": r.common, "failed": int(r.p99_abs_diff > 0.02) if r.common else 0,
                        "median_diff": r.median_abs_diff if r.common else float("nan")})
    for r in ser.itertuples(index=False):
        summary.append({"iso3": r.check[:3], "check": r.check, "checked": r.common, "failed": int(r.p99_abs_diff > 0.5) if r.common else 0,
                        "median_diff": r.median_abs_diff if r.common else float("nan")})
    ic = index_correlation(root)
    ic.to_parquet(verify_dir(root) / "index_corr.parquet", index=False)
    for r in ic.itertuples(index=False):
        summary.append({"iso3": r.iso3, "check": f"median company vs {r.index} (monthly correlation)", "checked": r.months,
                        "failed": int(not (r.correlation >= 0.6)), "median_diff": r.correlation})
    oi = oecd_index_checks(root)
    oi.to_parquet(verify_dir(root) / "oecd_index.parquet", index=False)
    for r in oi[oi["months"] > 0].itertuples(index=False):
        summary.append({"iso3": r.iso3, "check": f"OECD monthly share prices vs {r.index} ({r.basis}; monthly return correlation)",
                        "checked": r.months, "failed": int(not (r.correlation >= 0.9)), "median_diff": r.correlation})
    xi = exchange_index_checks(root)
    xi.to_parquet(verify_dir(root) / "exchange_index.parquet", index=False)
    for r in xi[xi["yahoo"] != ""].itertuples(index=False):
        summary.append({"iso3": r.iso3, "check": f"{r.exchange} vs {r.yahoo} daily returns (lag 0 match share)",
                        "checked": r.compared, "failed": int(not (r.match_lag0 >= 0.95)), "median_diff": r.match_lag0})
    ii = imf_index_checks(root)
    ii.to_parquet(verify_dir(root) / "imf_index.parquet", index=False)
    for r in ii[ii["months"] > 0].itertuples(index=False):
        summary.append({"iso3": r.iso3, "check": f"IMF share prices ({r.basis}) vs {r.index} (monthly return correlation)",
                        "checked": r.months, "failed": int(not (r.correlation >= 0.9)), "median_diff": r.correlation})
    ib = imf_bis_checks(root)
    ib.to_parquet(verify_dir(root) / "imf_bis.parquet", index=False)
    for r in ib.itertuples(index=False):
        summary.append({"iso3": r.iso3, "check": r.check, "checked": r.months,
                        "failed": int(r.share_within_025 < 0.9), "median_diff": r.median_abs_diff})
    tw = external_twn(root, log=log)  # reads cached TWSE days; never fetches
    if len(tw):
        for r in tw.itertuples(index=False):
            summary.append({"iso3": "TWN", "check": "Yahoo vs TWSE daily returns (lag 0 match share)", "checked": r.compared,
                            "failed": int(r.match_lag0 < 0.95), "median_diff": r.match_lag0})
    nq = external_usa_nasdaq(root, log=log)  # reads stored Nasdaq files; never fetches
    for r in nq.itertuples(index=False):
        summary.append({"iso3": "USA", "check": "Yahoo vs Nasdaq daily returns (lag 0 match share)", "checked": r.compared,
                        "failed": int(r.match_lag0 < 0.95), "median_diff": r.match_lag0})
    s = pd.DataFrame(summary).assign(as_of=str(date.today()))
    s.to_parquet(verify_dir(root) / "summary.parquet", index=False)
    return s
