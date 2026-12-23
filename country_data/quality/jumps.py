"""Every suspicious price jump behind verify's failed flag and the equity build's quality flag, one row per jump, with
the evidence needed to judge it: is it a real market move or a data error?

  python -m country_data jumps        (reads stored files only; also the first step of `equity build`)

Writes data/curated/verify/jumps.parquet (every jump with its verdict, the evidence in words and, for real ones, the
likely reason from jump_reasons.py) and data/curated/equity/corrections.parquet (the proven errors, which
prices.read_prices corrects whenever prices are read; the downloaded files stay as the source sent them).
The jumps are exactly the ones `verify.jump_kinds` (unit switches, unrecorded splits) and `summaries.spikes` count.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity import summaries
from country_data.quality import verify

BEFORE, AFTER = 20, 10  # trading days used for the normal volume and daily range around a jump


def find(v: np.ndarray) -> list[tuple[int, str]]:
    """(i, kind) for each jump between v[i] and v[i+1]: 'unit', 'split' or 'spike'. A jump can be only one kind."""
    with np.errstate(all="ignore"):
        r = v[1:] / v[:-1]
    r = np.where(np.isfinite(r) & (r > 0), r, 1.0)
    out = []
    for i in np.where((r > 1 + summaries.JUMP) | (r < 1 - summaries.JUMP) | (r < 1 / 1.9))[0]:
        after = v[i + 2:i + 2 + verify.REVERT_DAYS]
        if len(after) and np.any(np.abs(after / v[i] - 1) < summaries.REVERT_BAND):
            if abs(r[i] - 1) > summaries.JUMP:
                out.append((int(i), "spike"))
            continue
        kind = verify.lasting_jump(v, i)
        if kind:
            out.append((int(i), kind))
    return out


def _span(v: np.ndarray, volume: np.ndarray, day: np.ndarray, i: int, kind: str) -> dict:
    """For a spike: the day the price is back (`until`), and whether nobody traded on any day in between."""
    if kind != "spike":
        return {"until": None, "untraded": not volume[i + 1] > 0}
    after = v[i + 2:i + 2 + verify.REVERT_DAYS]
    n = int(np.argmax(np.abs(after / v[i] - 1) < summaries.REVERT_BAND))
    return {"until": day[i + 2 + n], "untraded": not bool((volume[i + 1:i + 2 + n] > 0).any())}


def _ticks(close: np.ndarray, i: int) -> float:
    """The jump in units of the smallest price change seen in the 60 days up to it."""
    w = close[max(0, i - 60):i + 2]
    d = np.abs(np.diff(w))
    d = d[d > 1e-4 * np.nanmedian(w)] if len(w) else d
    return float(abs(close[i + 1] - close[i]) / d.min()) if len(d) else np.nan


def scan(prices: pd.DataFrame) -> list[dict]:
    """The jumps of one company (prices as read by read_prices), with size, volume and range evidence."""
    p = prices.sort_values("date")
    c = pd.to_numeric(p["close"], errors="coerce")
    adj = pd.to_numeric(p["adj_close"], errors="coerce").fillna(c) if "adj_close" in p else c
    ok = ((adj > 0) & np.isfinite(adj)).to_numpy()
    v = adj.to_numpy(dtype=float)[ok]
    if len(v) < 3:
        return []
    found = find(v)
    if not found:
        return []
    q = {k: pd.to_numeric(p[k], errors="coerce").to_numpy(dtype=float)[ok] for k in ("open", "high", "low", "close", "volume")}
    day = p["date"].astype(str).str[:10].to_numpy()[ok]
    with np.errstate(all="ignore"):
        rng = np.where((q["low"] > 0) & (q["high"] > 0), q["high"] / q["low"] - 1, np.nan)
        rows = []
        for i, kind in found:
            j = i + 1  # the day of the jump
            vol0 = q["volume"][max(0, j - BEFORE):j]
            vol0 = float(np.nanmedian(vol0)) if len(vol0) and np.isfinite(vol0).any() else np.nan
            vol1 = q["volume"][j + 1:j + 1 + AFTER]
            r0 = rng[max(0, j - BEFORE):j]
            rows.append({
                "date": day[j], "prev_date": day[i], "kind": kind, "ratio": float(v[j] / v[i]),
                "raw_ratio": float(q["close"][j] / q["close"][i]) if q["close"][i] > 0 else np.nan,
                "price_before": float(q["close"][i]), "price_after": float(q["close"][j]), "volume": float(q["volume"][j]),
                "volume_x": float(q["volume"][j] / vol0) if vol0 > 0 else np.nan, "volume_normal": vol0,
                "volume_after_x": float(np.nanmedian(vol1) / vol0) if vol0 > 0 and len(vol1) else np.nan,
                "range": float(rng[j]), "range_normal": float(np.nanmedian(r0)) if np.isfinite(r0).any() else np.nan,
                "open_ratio": float(q["open"][j] / q["close"][i]) if q["close"][i] > 0 else np.nan,
                **_span(v, q["volume"], day, i, kind), "ticks": _ticks(q["close"], i),
                "idle_days": int((pd.Timestamp(day[j]) - pd.Timestamp(day[i])).days), "history": int(i)})
    return rows


def _market(args) -> pd.DataFrame:
    from country_data.equity.prices import price_path, read_prices
    root, iso3, symbols = args
    rows = []
    for s in symbols:
        f = price_path(root, iso3, s)
        if f.exists():
            rows += [{"iso3": iso3, "symbol": s, **e} for e in scan(read_prices(root, iso3, s, corrected=False))]
    return pd.DataFrame(rows)


def scan_all(root: Path, markets: list[str] | None = None, workers: int = 6) -> pd.DataFrame:
    """Every jump of every stored company (or of the given markets)."""
    from concurrent.futures import ProcessPoolExecutor
    from country_data.equity.prices import equity_dir
    base = equity_dir(Path(root)) / "prices"
    jobs = []
    for d in sorted(base.iterdir()):
        if d.is_dir() and (markets is None or d.name in markets):
            syms = sorted(x.name.removesuffix(".parquet") for x in d.glob("*.parquet"))
            jobs += [(root, d.name, syms[i:i + 400]) for i in range(0, len(syms), 400)]
    with ProcessPoolExecutor(workers) as ex:
        parts = [x for x in ex.map(_market, jobs) if len(x)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


# ---------------------------------------------------------------- the verdict on each jump
# Tested on 23 Dec 2026 against Nasdaq's own prices (ten years, 2,202 real jumps and 44 errors) and 2,612 errors put
# into clean US histories, with the limits chosen on half of the companies and scored on the other half:
#   a jump called real was real in 99.0% of cases (all of the split-like ones);
#   a jump called error by its trading pattern alone was an error in only half of the US cases, so nothing is corrected
#   on the pattern alone. Outside the US the company's other listing did not move in 753 of 756 such cases.
# Research behind the signals: price moves on news days carry on and those without news reverse (Boudoukh, Feldman,
# Kogan and Richardson, Review of Financial Studies 2019).
ACTIVE = 1.5      # shares traded AND money traded at least this many times normal. A missed split changes only the
#                   first, a unit mix-up only the second; news raises both
WIDE_DAY = 0.20   # the day's high is at least 20% above its low: the price really travelled
CALM_DAY = 0.05
MOVED, STILL = 0.6, 0.3   # another price source moved at least 60%, or less than 30%, of this jump (in logs)
# largest legal move in a normal day; far below a doubling or halving. India: NSE's price-band page (shares with
# derivatives have no fixed band); Taiwan 10% (7% before June 2015); China 10-30% by board; Thailand 30%; Korea 30%
# (15% before June 2015). A share back from a long suspension may move freely, hence IDLE.
DAILY_LIMIT = {"IND": 20, "TWN": 10, "CHN": 30, "THA": 30, "KOR": 30}
IDLE = 10
FEW_TICKS = 6.01  # US jumps of 3 to 6 price ticks: all 24 that Nasdaq's prices cover were real


def pattern(e: pd.DataFrame) -> pd.Series:
    """'real', 'error', 'unclear' or 'no trade' from the day's trading alone."""
    money = e["volume_x"] * e["price_after"] / e["price_before"]
    active = pd.concat([e["volume_x"], money], axis=1).min(axis=1)
    calm = (e["range"] < CALM_DAY) & (e["range"] / e["range_normal"] < 3)
    out = np.select([e["untraded"].astype(bool), active.isna(), (active >= ACTIVE) & (e["range"] >= WIDE_DAY),
                     ((active < ACTIVE) & ((e["range"] < WIDE_DAY) | (e["kind"] != "spike"))) | calm],
                    ["no trade", "unclear", "real", "error"], "unclear")
    return pd.Series(out, index=e.index)


def _source(dates, close) -> tuple[np.ndarray, np.ndarray]:
    """Another price source as (day numbers, log prices), sorted."""
    d = pd.to_datetime(pd.Series(dates)).to_numpy().astype("datetime64[D]").astype(np.int64)
    o = np.argsort(d, kind="stable")
    return d[o], np.log(np.asarray(close, dtype=float)[o])


def _moved(src: tuple[np.ndarray, np.ndarray], prev: int, day: int, ratio: float) -> float | None:
    """How much of the jump another source of the same company shows (prev and day are day numbers): its largest one-day
    move from the day before the jump to 4 days after, or its whole move over the gap since the last price, whichever is
    larger (a share that did not trade for months catches up in one step). None when it has too few prices to tell."""
    d, v = src
    lo, at, hi = np.searchsorted(d, [day - 12, day, day + 7])
    if at - lo < 3 or hi - at < 2:
        return None
    y = np.log(ratio)
    r, when = np.diff(v[lo:hi]), d[lo + 1:hi]
    r = r[(when >= day - 1) & (when <= day + 4)] * np.sign(y)
    best = max(float(r.max()), 0.0) if len(r) else 0.0
    start = np.searchsorted(d, prev, side="right") - 1      # its last price up to the share's previous trade
    if start < 0 or prev - d[start] > 12:
        return None if day - prev > 12 else best / abs(y)
    whole = float(max((v[at:min(hi, at + 3)] - v[start]) * np.sign(y)))
    return max(best, whole) / abs(y)


class Evidence:
    """Second sources for one run: Nasdaq's US prices, the company's other listings, Yahoo's split records."""

    def __init__(self, root: Path):
        from country_data.equity.prices import equity_dir
        self.root, eq = Path(root), equity_dir(Path(root))
        self.nasdaq = {}
        f = eq / "exchange" / "USA" / "nasdaq_daily.parquet"
        if f.exists():
            n = pd.read_parquet(f, columns=["symbol", "date", "close"])
            n = n[n["close"] > 0]
            self.nasdaq = {k: _source(g["date"], g["close"]) for k, g in n.groupby("symbol")}
        co = pd.read_parquet(eq / "company.parquet", columns=["symbol", "iso3"])
        self.home = dict(zip(co["symbol"], co["iso3"]))
        self.lines: dict[str, list[str]] = {}
        f = eq / "classification.parquet"
        if f.exists():
            c = pd.read_parquet(f, columns=["symbol", "listing_type", "primary_symbol"])
            c = c[(c["listing_type"] == "secondary") & c["primary_symbol"].notna()]
            fam: dict[str, set] = {}
            for s, p in zip(c["symbol"], c["primary_symbol"]):
                fam.setdefault(p, {p}).add(s)
            self.lines = {x: sorted(m - {x}) for m in fam.values() for x in m}
        self._line, self._split = {}, {}

    def line(self, symbol: str) -> tuple | None:
        """Another listing's prices on days it traded, as stored (no corrections)."""
        from country_data.equity.prices import price_path
        if symbol not in self._line:
            f = price_path(self.root, self.home.get(symbol, "-"), symbol)
            p = pd.read_parquet(f, columns=["date", "adj_close", "volume"]) if f.exists() else pd.DataFrame()
            p = p[(p["adj_close"] > 0) & (pd.to_numeric(p["volume"], errors="coerce") > 0)] if len(p) else p
            self._line[symbol] = _source(p["date"], p["adj_close"]) if len(p) else None
        return self._line[symbol]

    def splits(self, iso3: str, symbol: str) -> list[tuple[str, float]]:
        from country_data.equity.prices import action_path
        if symbol not in self._split:
            f = action_path(self.root, iso3, symbol)
            a = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=["date", "split"])
            a = a[pd.to_numeric(a["split"], errors="coerce").fillna(0) > 0]
            self._split[symbol] = [(str(d)[:10], float(x)) for d, x in zip(a["date"], a["split"])]
        return self._split[symbol]


def judge(e: pd.DataFrame, ev: Evidence) -> pd.DataFrame:
    """Add to each jump `why` in words, `proven` for errors that a second piece of evidence confirms (only those are
    corrected), and `verdict`:
      real     the market moved the price
      thin     a real trade in a share that normally does not trade. In the US 128 of 129 such jumps are in Nasdaq's own
               prices too; elsewhere there is no second source, so the label rests on that
      tick     a few price ticks in a penny share
      error    a data error, proven or suspected
      unclear  the evidence is missing or points both ways"""
    e = e.reset_index(drop=True).copy()
    e["pattern"] = pattern(e)
    out = []
    for r in e.itertuples(index=False):
        k = r.ratio if r.ratio >= 1 else 1 / r.ratio
        prev, day = (int(np.datetime64(d, "D").astype(np.int64)) for d in (r.prev_date, r.date))
        later = float(np.prod([x for d, x in ev.splits(r.iso3, r.symbol) if d > r.date] or [1.0]))
        traded = min(r.price_before, r.price_after) * later  # undo the splits that came afterwards
        seen, names = [], []
        nq = _moved(ev.nasdaq[r.symbol], prev, day, r.ratio) if r.iso3 == "USA" and r.symbol in ev.nasdaq else None
        if nq is not None:
            seen.append(nq)
            names.append("Nasdaq's own prices")
        for o in ev.lines.get(r.symbol, [])[:6]:
            z = ev.line(o)
            m = _moved(z, prev, day, r.ratio) if z is not None else None
            if m is not None:
                seen.append(m)
                names.append(f"its listing {o}")
        moved = [n for n, m in zip(names, seen) if m >= MOVED]
        still = [n for n, m in zip(names, seen) if m < STILL]
        split = next((x for d, x in ev.splits(r.iso3, r.symbol) if abs(int(np.datetime64(d, "D").astype(np.int64)) - day) <= 3
                      and abs(np.log((x if x >= 1 else 1 / x) / k)) < 0.05), None) if r.kind == "split" else None
        limit = DAILY_LIMIT.get(r.iso3) if r.idle_days <= IDLE and r.history >= 10 else None
        size = f"{r.ratio:.2f}x" if r.ratio >= 1 else f"{100 * (r.ratio - 1):.0f}%"
        busy = f"{r.volume_x:,.0f} times its normal volume" if r.volume_x >= 2 else "normal volume"
        verdict, why, proven = "unclear", "", False
        if r.kind == "split" and traded < verify.MIN_SPLIT_PRICE:
            verdict, why = "tick", f"traded near {traded:.4g} per share that day: one or two price ticks"
        elif r.kind == "spike" and r.ticks <= FEW_TICKS and traded < verify.MIN_SPLIT_PRICE and r.pattern != "no trade":
            verdict, why = "tick", f"traded near {traded:.4g} per share that day: a step of {max(1, round(r.ticks))} price tick(s)"
        elif r.kind == "unit" or verify.is_unit(k):
            verdict, proven = ("unclear", False) if r.pattern == "real" else ("error", True)
            why = "a 100-fold step: the quote switched between the currency and its hundredth (pence, cents, agorot)"
        elif moved and not (still and "Nasdaq" in still[0]):
            verdict, why = "real", f"{moved[0]} moved with it, on {busy}"
        elif split is not None and r.pattern != "real":
            verdict, proven = "error", True
            why = f"a {max(split, 1 / split):g}-for-1 split is on record for that day and the price history is not adjusted for it properly"
        elif still and r.pattern != "real":
            verdict, proven, why = "error", True, f"{still[0]} did not move" + ("; nobody traded the share that day" if r.pattern == "no trade" else "")
        elif r.pattern == "real" and not still:
            verdict, why = "real", f"traded at {busy} and moved {100 * r.range:.0f}% within the day"
        elif r.kind == "split" and limit and r.pattern in ("error", "no trade"):
            verdict, proven, why = "error", True, f"larger than the exchange allows in a day ({limit}%), on {busy}: an unrecorded split or bonus"
        elif r.pattern == "unclear" and r.volume > 0 and not r.volume_normal > 0 and not (r.kind == "split" and limit):
            verdict, why = "thin", (f"a trade of {r.volume:,.0f} shares in a share that normally does not trade: "
                                    "the price caught up in one step")
        elif r.pattern == "no trade":
            verdict, proven, why = "error", r.kind == "spike", "nobody traded the share that day: a quote, not a price"
        elif r.pattern == "error":
            verdict, why = "error", f"a calm day on {busy}: looks like a data error, not proven"
        else:
            why = "the evidence points both ways" if seen else "too little trading to tell"
        out.append((verdict, proven, why, size, round(traded, 6)))
    e[["verdict", "proven", "why", "size", "traded_price"]] = pd.DataFrame(out, index=e.index)
    return e


# ---------------------------------------------------------------- corrections for the proven errors

def wrong_unit_today(root: Path, judged: pd.DataFrame) -> set[str]:
    """Companies whose newest stored price is itself in the wrong unit: price x shares is about 100 times off the market
    value in the universe table. (23 Dec 2026: right for 254 of 287 companies with a unit switch, wrong for 27.)"""
    from country_data.equity.prices import equity_dir, price_path
    co = pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol", "iso3", "market_cap", "shares_outstanding"])
    co = co[co["symbol"].isin(set(judged.loc[judged["kind"] == "unit", "symbol"]))]
    out = set()
    for r in co.itertuples(index=False):
        f = price_path(root, r.iso3, r.symbol)
        if not (r.market_cap or 0) > 0 or not (r.shares_outstanding or 0) > 0 or not f.exists():
            continue
        p = pd.read_parquet(f, columns=["close"])["close"].dropna()
        k = float(p.iloc[-1]) * r.shares_outstanding / r.market_cap if len(p) else 1.0
        if verify.is_unit(k if k >= 1 else 1 / k):
            out.add(r.symbol)
    return out


def corrections(judged: pd.DataFrame, yahoo: set[str], wrong_today: set[str] = frozenset()) -> pd.DataFrame:
    """One row per proven error, as country_data.equity.prices.apply_corrections reads them. A change of unit is put
    right on the side before it, so today's price stands; for a company in wrong_today, whose newest price is the
    wrong one, the last change is put right on the side after it."""
    units = judged[(judged["kind"] == "unit") & judged["proven"].astype(bool) & judged["symbol"].isin(wrong_today)]
    last = units.sort_values("date").groupby("symbol")["date"].last().to_dict()
    rows = []
    for r in judged[judged["proven"].astype(bool)].itertuples(index=False):
        k = r.ratio if r.ratio >= 1 else 1 / r.ratio
        hundred = verify.is_unit(k)
        if r.kind == "spike":
            action, exact = ("window", 1 / 100 if r.ratio > 1 else 100.0) if hundred else ("drop", 1.0)
        else:
            s = 100 if hundred else min(verify.SPLIT_RATIOS, key=lambda x: abs(k / x - 1))
            action, exact = "scale", float(s if r.ratio > 1 else 1 / s)
            if last.get(r.symbol) == r.date:
                action, exact = "after", 1 / exact
        rows.append({"iso3": r.iso3, "symbol": r.symbol, "prev_date": r.prev_date, "date": r.date, "until": r.until,
                     "ratio": r.ratio, "action": action, "factor": exact,
                     "shares": 1 / exact if action == "scale" and not hundred else 1.0,
                     "adj_only": r.symbol not in yahoo, "why": r.why})
    cols = ["iso3", "symbol", "prev_date", "date", "until", "ratio", "action", "factor", "shares", "adj_only", "why"]
    return pd.DataFrame(rows, columns=cols)


def run(root: Path, workers: int = 6, log=print) -> pd.DataFrame:
    """Scan, judge and write curated/verify/jumps.parquet and curated/equity/corrections.parquet."""
    from country_data.equity.prices import _write, corrections_path, equity_dir
    root = Path(root)
    e = scan_all(root, workers=workers)
    ev = Evidence(root)
    j = judge(e, ev)
    if (root / "raw" / "sec" / "submissions.zip").exists():
        from country_data.quality.jump_reasons import explain
        j = explain(j, root, ev.lines, ev.splits)
    _write(verify.verify_dir(root) / "jumps.parquet", j)
    c = corrections(j, set(pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol"])["symbol"]),
                    wrong_unit_today(root, j))
    _write(corrections_path(root), c)
    log(f"{len(j):,} jumps in {j['symbol'].nunique():,} companies: {j['verdict'].value_counts().to_dict()}; "
        f"{len(c):,} proven errors corrected in {c['symbol'].nunique():,} companies")
    return j


def refresh_reasons(root: Path, log=print) -> pd.DataFrame:
    """The reasons again (after `fetch_announcements` stored more texts); verdicts and corrections stay as they are."""
    from country_data.equity.prices import _write
    from country_data.quality.jump_reasons import explain
    f = verify.verify_dir(Path(root)) / "jumps.parquet"
    j, ev = pd.read_parquet(f), Evidence(Path(root))
    j = explain(j.drop(columns=["reason", "reason_kind", "reason_link"], errors="ignore"), Path(root), ev.lines, ev.splits)
    _write(f, j)
    log(f"reasons: {int(j['reason'].fillna('').str.contains(': \"').sum()):,} with the announcement's title")
    return j
