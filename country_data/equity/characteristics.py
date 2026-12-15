"""Monthly price-based characteristics per company, for all markets (plan phase 1).

  python -m country_data equity characteristics [--country ...]

Writes equity/characteristics/<ISO3>.parquet: one row per company and month, built only from prices up to that
month's last trading day (`available_from`), so a value dated month t can be used to form a portfolio held in
month t+1. Also equity/characteristics_latest.parquet (each company's latest row, for the screener) and
equity/characteristic_portfolios.parquet (country long-short decile returns, used to check the signals against
published factors).

Definitions (daily data are the stored adjusted close and OHLC; windows in trading days):
  ret_1m        month-end to month-end return (adjusted close)
  mom_12_1      return from the end of month t-12 to the end of t-1 (the most recent month skipped)
  mom_6_1       return from the end of t-6 to the end of t-1
  vol_3m        standard deviation of daily log returns over 63 days, annualised (sqrt 252); >= 40 days
  max_ret_1m    largest daily return within the month; >= 15 days
  skew_12m      skewness of daily log returns over 252 days; >= 150 days
  high52        adjusted close over its 252-day maximum; >= 150 days
  zero_ret_3m   share of zero-return days over 63 days (an illiquidity proxy)
  amihud_3m     mean of |daily return| / traded value in USD million over 63 days; >= 40 days with volume.
                FX is the rate known on or before each month end.
  spread_cs_1m  Corwin and Schultz (2012, JF) high-low estimator: mean of two-day estimates, negatives set to 0,
                with their overnight-gap adjustment; >= 15 valid days
  spread_ar_1m  Abdi and Ranaldo (2017, RFS) close-high-low estimator, monthly version
                sqrt(max(4 * mean[(c_t - eta_t)(c_t - eta_t+1)], 0)); >= 15 valid days
  spread_*_12m  mean of the monthly estimates over the last 12 months (>= 6), steadier than one month
  beta_36m      slope of monthly ret_1m on the market's equal-weight return (the country's "All sectors (listed
                today)" row), 36 months, >= 24; ivol_36m is the residual standard deviation, annualised
Two-day spread pairs spanning a corporate action (a change in adjusted/close above 1%) are skipped.

Left out on purpose: size, value and turnover. The store has today's market cap and share count only, and using
them for past months would leak future information. They wait for point-in-time share counts.
"""
from __future__ import annotations

import math
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir, price_path, read_prices

CHAR_VERSION = 1
COLUMNS = ["ret_1m", "mom_12_1", "mom_6_1", "vol_3m", "max_ret_1m", "skew_12m", "high52", "zero_ret_3m",
           "amihud_3m", "spread_cs_1m", "spread_ar_1m", "spread_cs_12m", "spread_ar_12m", "beta_36m", "ivol_36m"]
K = 3 - 2 * math.sqrt(2)


# ---------------------------------------------------------------- spread estimators

def corwin_schultz(h: np.ndarray, l: np.ndarray, c: np.ndarray, ok: np.ndarray | None = None) -> float:
    """Mean of two-day Corwin-Schultz spreads (negatives set to 0). h, l, c are one month of daily prices in
    order; ok[i] says whether the pair (i, i+1) is usable. Day i+1's range is shifted by the overnight gap when the
    whole range lies above or below the previous close."""
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    if len(h) < 2:
        return float("nan")
    h1, l1 = h[1:].copy(), l[1:].copy()
    up = l1 > c[:-1]
    down = h1 < c[:-1]
    shift = np.where(up, l1 - c[:-1], np.where(down, h1 - c[:-1], 0.0))
    h1, l1 = h1 - shift, l1 - shift
    with np.errstate(divide="ignore", invalid="ignore"):  # unusable pairs are dropped below
        beta = np.log(h[:-1] / l[:-1]) ** 2 + np.log(h1 / l1) ** 2
        gamma = np.log(np.maximum(h[:-1], h1) / np.minimum(l[:-1], l1)) ** 2
        alpha = (np.sqrt(2 * beta) - np.sqrt(beta)) / K - np.sqrt(gamma / K)
        s = 2 * (np.exp(alpha) - 1) / (1 + np.exp(alpha))
    if ok is not None:
        s = s[np.asarray(ok, bool)]
    s = s[np.isfinite(s)]
    return float(np.maximum(s, 0).mean()) if len(s) else float("nan")


def abdi_ranaldo(h: np.ndarray, l: np.ndarray, c: np.ndarray, ok: np.ndarray | None = None) -> float:
    """Monthly Abdi-Ranaldo spread: sqrt(max(4 * mean((c_t - eta_t)(c_t - eta_t+1)), 0)), eta = log mid-range."""
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    if len(h) < 2:
        return float("nan")
    with np.errstate(divide="ignore", invalid="ignore"):
        eta = (np.log(h) + np.log(l)) / 2
        lc = np.log(c)
        prod = (lc[:-1] - eta[:-1]) * (lc[:-1] - eta[1:])
    if ok is not None:
        prod = prod[np.asarray(ok, bool)]
    prod = prod[np.isfinite(prod)]
    return float(math.sqrt(max(4 * prod.mean(), 0))) if len(prod) else float("nan")


# ---------------------------------------------------------------- one company

def symbol_chars(prices: pd.DataFrame, usd_per_unit: pd.Series | float | None) -> pd.DataFrame:
    """Monthly characteristics for one company's daily prices (beta is added later, per market)."""
    from country_data.equity.summaries import trim_placeholder
    p = trim_placeholder(prices)
    p = p[p["adj_close"] > 0].copy()
    if len(p) < 30:
        return pd.DataFrame()
    p["date"] = pd.to_datetime(p["date"]).astype("datetime64[ns]")
    p = p.sort_values("date").reset_index(drop=True)
    adj = p["adj_close"].astype(float)
    r = adj.pct_change()
    lr = np.log(adj).diff()
    vol = pd.to_numeric(p["volume"], errors="coerce")
    close = p["close"].astype(float)
    daily = pd.DataFrame({"date": p["date"]})
    daily["vol_3m"] = lr.rolling(63, min_periods=40).std() * math.sqrt(252)
    daily["skew_12m"] = lr.rolling(252, min_periods=150).skew()
    daily["high52"] = adj / adj.rolling(252, min_periods=150).max()
    daily["zero_ret_3m"] = (r == 0).astype(float).where(r.notna()).rolling(63, min_periods=40).mean()
    rate = None
    if isinstance(usd_per_unit, (int, float)):
        rate = np.full(len(daily), float(usd_per_unit))
    elif usd_per_unit is not None and len(usd_per_unit):
        fx = usd_per_unit.sort_index()
        fx.index = pd.DatetimeIndex(fx.index).as_unit("ns")
        rate = pd.merge_asof(daily[["date"]], fx.rename("fx").to_frame(), left_on="date", right_index=True,
                             direction="backward", tolerance=pd.Timedelta(days=40))["fx"].to_numpy()
    if rate is not None:
        value = close.to_numpy() * vol.to_numpy() * rate / 1e6
        with np.errstate(divide="ignore", invalid="ignore"):
            illiq = np.where(value > 0, r.abs().to_numpy() / value, np.nan)
        daily["amihud_3m"] = pd.Series(illiq).rolling(63, min_periods=40).mean()
    else:
        daily["amihud_3m"] = np.nan
    month = p["date"].dt.to_period("M")
    # two-day spread pairs: valid OHLC on both days and no corporate action between them
    o, h, l = (pd.to_numeric(p[c], errors="coerce").astype(float) for c in ("open", "high", "low"))
    valid = (o > 0) & (h > 0) & (l > 0) & (close > 0) & (h >= l) & (close <= h * 1.0001) & (close >= l * 0.9999)
    factor = adj / close
    no_action = (factor / factor.shift(-1) - 1).abs() < 0.01
    pair_ok = (valid & valid.shift(-1, fill_value=False) & no_action & (month == month.shift(-1))).to_numpy()
    cs, ar = {}, {}
    hv, lv, cv = h.to_numpy(), l.to_numpy(), close.to_numpy()
    for m, idx in p.groupby(month).indices.items():
        idx = np.sort(idx)
        if valid.iloc[idx].sum() < 15:
            continue
        ok = pair_ok[idx[:-1]]
        if ok.sum() < 10:
            continue
        cs[m] = corwin_schultz(hv[idx], lv[idx], cv[idx], ok)
        ar[m] = abdi_ranaldo(hv[idx], lv[idx], cv[idx], ok)
    tail = daily.groupby(month).tail(1)
    last = tail.set_index(month.loc[tail.index])
    count = r.groupby(month).count()
    maxr = r.groupby(month).max().where(count >= 15)
    # a full calendar of months, so shifts below are by month, not by row
    months = pd.period_range(month.iloc[0], month.iloc[-1], freq="M")
    adj_m = adj.groupby(month).last().reindex(months)
    out = pd.DataFrame(index=months)
    out["available_from"] = p["date"].groupby(month).max().reindex(months).dt.date
    out["ret_1m"] = adj_m / adj_m.shift(1) - 1
    out["mom_12_1"] = adj_m.shift(1) / adj_m.shift(12) - 1
    out["mom_6_1"] = adj_m.shift(1) / adj_m.shift(6) - 1
    for col in ("vol_3m", "skew_12m", "high52", "zero_ret_3m", "amihud_3m"):
        out[col] = last[col].reindex(months)
    out["max_ret_1m"] = maxr.reindex(months)
    out["spread_cs_1m"] = pd.Series(cs, dtype=float).reindex(months)
    out["spread_ar_1m"] = pd.Series(ar, dtype=float).reindex(months)
    out["spread_cs_12m"] = out["spread_cs_1m"].rolling(12, min_periods=6).mean()
    out["spread_ar_12m"] = out["spread_ar_1m"].rolling(12, min_periods=6).mean()
    out = out[out["available_from"].notna()]  # months with no trading at all carry no row
    out.index = out.index.to_timestamp(how="end").normalize()
    return out.rename_axis("month").reset_index()


def add_betas(panel: pd.DataFrame, market: pd.Series) -> pd.DataFrame:
    """beta_36m and ivol_36m from monthly returns against the market's equal-weight return (same month)."""
    if panel.empty:
        return panel
    mk = market.rename("mkt")
    df = panel.merge(mk, left_on="month", right_index=True, how="left").sort_values(["symbol", "month"])
    both = df["ret_1m"].notna() & df["mkt"].notna()
    x = df["mkt"].where(both)
    y = df["ret_1m"].where(both)
    roll = lambda s: s.groupby(df["symbol"]).rolling(36, min_periods=24)
    mx, my = roll(x).mean().droplevel(0), roll(y).mean().droplevel(0)
    mxy, mxx, myy = roll(x * y).mean().droplevel(0), roll(x * x).mean().droplevel(0), roll(y * y).mean().droplevel(0)
    cov, varx, vary = mxy - mx * my, mxx - mx * mx, myy - my * my
    beta = cov / varx.where(varx > 1e-12)
    resid_var = (vary - beta * cov).clip(lower=0)
    df["beta_36m"] = beta
    df["ivol_36m"] = np.sqrt(resid_var * 12)
    return df.drop(columns="mkt")


def _country(args) -> tuple[str, int]:
    root, iso3, universe = args
    from country_data.core.viewdata import Data
    data = Data(Path(root))
    out = []
    for sym, ccy in zip(universe["symbol"], universe["currency"]):
        path = price_path(root, iso3, sym)
        if not path.exists():
            continue
        prices = read_prices(root, iso3, sym)
        if prices.empty:
            continue
        per_usd = data.per_usd(ccy, iso3) if ccy != "USD" else None
        usd = 1.0 if ccy == "USD" else ((1 / per_usd) if per_usd is not None else None)
        c = symbol_chars(prices, usd)
        if len(c):
            out.append(c.assign(symbol=sym))
    panel = pd.concat(out, ignore_index=True) if out else pd.DataFrame()
    cs_path = equity_dir(root) / "country_sector.parquet"
    if len(panel) and cs_path.exists():
        from country_data.equity.summaries import ALL_LISTED
        cs = pd.read_parquet(cs_path)
        mk = cs[(cs["iso3"] == iso3) & (cs["sector"] == ALL_LISTED)].set_index("month")["ew_ret_local"]
        mk.index = pd.to_datetime(mk.index).astype("datetime64[ns]")
        panel["month"] = pd.to_datetime(panel["month"]).astype("datetime64[ns]")
        panel = add_betas(panel, mk)
    d = equity_dir(root) / "characteristics"
    d.mkdir(parents=True, exist_ok=True)
    if len(panel):
        panel = panel[["symbol", "month", "available_from", *[c for c in COLUMNS if c in panel]]]
        panel.assign(char_version=CHAR_VERSION).to_parquet(d / f"{iso3}.parquet", index=False)
    return iso3, len(panel)


# ---------------------------------------------------------------- long-short check portfolios

SIGNALS = {"mom_12_1": 1, "rev": -1, "vol_3m": -1, "beta_36m": -1, "amihud_3m": 1, "high52": 1}


def portfolios(root: Path, eligible: pd.DataFrame) -> pd.DataFrame:
    """Equal-weight top-minus-bottom decile return in month t+1 for signals known at the end of month t, per
    market, over primary common stock without quality flags and with adjusted prices. `rev` sorts on ret_1m."""
    rows = []
    ok = set(eligible["symbol"])
    for f in sorted((equity_dir(root) / "characteristics").glob("*.parquet")):
        df = pd.read_parquet(f)
        df = df[df["symbol"].isin(ok)].sort_values(["symbol", "month"])
        df["next_ret"] = df.groupby("symbol")["ret_1m"].shift(-1)
        df["rev"] = df["ret_1m"]
        for sig, sign in SIGNALS.items():
            s = df.dropna(subset=[sig, "next_ret"])
            if s.empty:
                continue
            q = s.groupby("month")[sig].rank(pct=True)
            n = s.groupby("month")[sig].transform("size")
            s = s.assign(q=q, n=n)[n >= 50]
            top = s[s["q"] > 0.9].groupby("month")["next_ret"].mean()
            bot = s[s["q"] <= 0.1].groupby("month")["next_ret"].mean()
            ls = (top - bot) * sign
            cnt = s.groupby("month").size()
            for m, v in ls.dropna().items():
                # the return is earned in the month after the sort
                rows.append({"iso3": f.stem, "signal": sig, "month": (pd.Timestamp(m) + pd.offsets.MonthEnd(1)),
                             "ls_ret": float(v), "n": int(cnt.get(m, 0))})
    return pd.DataFrame(rows)


def french_check(root: Path, ports: pd.DataFrame) -> pd.DataFrame:
    """Correlation of our US momentum long-short with Ken French's UMD (data/raw/french, `bulk benchmarks`)."""
    import io
    import zipfile
    z = Path(root) / "raw" / "french" / "F-F_Momentum_Factor_CSV.zip"
    if not z.exists() or ports.empty:
        return pd.DataFrame()
    with zipfile.ZipFile(z) as zz:
        text = zz.read(zz.namelist()[0]).decode("latin-1")
    lines = [ln for ln in text.splitlines() if ln[:6].strip().isdigit() and len(ln.split(",")[0].strip()) == 6]
    umd = pd.read_csv(io.StringIO("ym,umd\n" + "\n".join(lines)))
    umd["month"] = pd.to_datetime(umd["ym"].astype(str), format="%Y%m") + pd.offsets.MonthEnd(0)
    umd["umd"] = pd.to_numeric(umd["umd"], errors="coerce") / 100
    ours = ports[(ports["iso3"] == "USA") & (ports["signal"] == "mom_12_1")][["month", "ls_ret"]]
    ours["month"] = pd.to_datetime(ours["month"])
    m = ours.merge(umd[["month", "umd"]], on="month").dropna()
    if len(m) < 24:
        return pd.DataFrame()
    return pd.DataFrame([{"iso3": "USA", "check": "momentum long-short vs Ken French UMD (monthly correlation)",
                          "checked": int(len(m)), "failed": 0, "median_diff": float(m["ls_ret"].corr(m["umd"])),
                          "first": m["month"].min().date().isoformat(), "last": m["month"].max().date().isoformat()}])


def build(root: Path, countries: list[str] | None = None, processes: int = 4, log=print) -> dict:
    from country_data.equity.summaries import universe
    root = Path(root)
    u, cls = universe(root)
    countries = countries or sorted(u["iso3"].unique())
    jobs = [(str(root), c, u[u["iso3"] == c][["symbol", "currency"]]) for c in countries]
    with ProcessPoolExecutor(max_workers=max(1, min(processes, os.cpu_count() or 1))) as ex:
        for iso3, n in ex.map(_country, jobs):
            log(f"{iso3}: {n:,} company-month rows")
    d = equity_dir(root)
    latest = []
    for f in sorted((d / "characteristics").glob("*.parquet")):
        df = pd.read_parquet(f)
        latest.append(df.sort_values("month").groupby("symbol").tail(1))
    lt = pd.concat(latest, ignore_index=True) if latest else pd.DataFrame()
    lt.rename(columns={"month": "char_month"}).to_parquet(d / "characteristics_latest.parquet", index=False)
    stats = pd.read_parquet(d / "company_stats.parquet", columns=["symbol", "quality_flag"])
    ok = cls[(cls["listing_type"] == "primary") & (cls["security_type"] == "Common") & cls["adjusted"].astype(bool)]
    ok = ok.merge(stats, on="symbol")
    ok = ok[~ok["quality_flag"].astype(bool)]
    ports = portfolios(root, ok)
    ports.to_parquet(d / "characteristic_portfolios.parquet", index=False)
    check = french_check(root, ports)
    if len(check):
        check.to_parquet(d / "characteristic_checks.parquet", index=False)
        log(f"check: US momentum vs French UMD correlation {check['median_diff'].iat[0]:.2f} "
            f"over {check['checked'].iat[0]} months")
    return {"latest": len(lt), "portfolio_rows": len(ports), "check": check}
