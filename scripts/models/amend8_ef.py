"""Amendment 8 (e) and (f) on the combined predictions (registered models of the base run plus the follow-ups):
(e) long-only top decile minus the equal-weight return of all tradable stocks in the market-month, net of the long
leg's costs (replaced fraction x mean spread, as in _decile_ls_net); (f) deflated Sharpe ratio of the net
long-short, SR variance across these models, trial count from the ladder registry (trials.jsonl). Winsorised returns y.

    ../venv/bin/python scripts/models/amend8_ef.py  ->  data/curated/ml/runs/20261205-134924-amend8/ef.json
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "models" / "dl"))
from country_data.models.ladder import MIN_STOCKS, _decile_ls_net, _spreads, _summ, add_rank_averages  # noqa: E402
from dsr import deflated_sharpe, trial_count  # noqa: E402

RUNS = ROOT / "data" / "curated" / "ml" / "runs"
BASE, FOL = "20261204-215000-amend7", "20261205-134924-amend8"
MODELS = ["ols3", "enet", "lgbm", "mlp", "avg", "lgbm_huber", "enet_stock", "lgbm_stock", "rank_avg3", "rank_avg4"]


def long_only_net(d: pd.DataFrame, pred: str) -> pd.Series:
    x = d[["iso3", "month", "symbol", pred, "y", "spread"]].dropna(subset=[pred, "y"])
    n = x.groupby(["iso3", "month"], observed=True)[pred].transform("size")
    x = x[n >= MIN_STOCKS]
    mkt = x.groupby(["iso3", "month"], observed=True)["y"].mean()
    q = x.groupby(["iso3", "month"], observed=True)[pred].rank(pct=True)
    top = x[q > 0.9].copy()
    top["spread"] = top["spread"].fillna(top.groupby(["iso3", "month"], observed=True)["spread"].transform("median"))
    g = top.groupby(["iso3", "month"], observed=True)
    members = g["symbol"].agg(lambda s: frozenset(map(str, s)))
    prev = members.groupby(level="iso3", observed=True).shift(1)
    repl = pd.Series([1.0 if not isinstance(p, frozenset) else 1 - len(m & p) / max(len(m), 1)
                      for m, p in zip(members, prev)], index=members.index)
    return (g["y"].mean() - repl * g["spread"].mean() - mkt).dropna()


def main():
    keys = ["symbol", "month"]
    b = pd.read_parquet(RUNS / BASE / "predictions.parquet")
    f = pd.read_parquet(RUNS / FOL / "predictions.parquet")
    for d in (b, f):
        d["month"] = pd.to_datetime(d["month"]).astype("datetime64[ns]")
        d["symbol"] = d["symbol"].astype(str)
    d = b.merge(f[keys + ["lgbm_huber", "enet_stock", "lgbm_stock"]], on=keys)
    add_rank_averages(d)
    d = d[d["tradable"]]
    d = d.merge(_spreads(ROOT / "data", sorted(d["iso3"].astype(str).unique())), on=keys, how="left")
    pooled = lambda s: s.groupby(level="month").mean()
    net_ls = {m: pooled(_decile_ls_net(d, m)) for m in MODELS}
    sr = [s.mean() / s.std(ddof=1) for s in net_ls.values()]
    var_sr, n = float(np.var(sr, ddof=1)), trial_count(("ml",))  # amendment 8 (f): the ladder registry only
    out = {"note": "winsorised returns; long-only = top decile minus equal-weight market, net of the long leg's costs",
           "n_trials": n, "var_sr_monthly": var_sr, "models": {}}
    for m in MODELS:
        lo = pooled(long_only_net(d, m))
        out["models"][m] = {"long_only_net": _summ(lo, True), "net_long_short": _summ(net_ls[m], True),
                            "deflated_net_long_short": deflated_sharpe(net_ls[m].to_numpy(), var_sr, n)}
        o = out["models"][m]
        print(f"{m:10s} long-only net {o['long_only_net']['ann_mean'] * 100:+5.1f}% a year (Sharpe {o['long_only_net']['sharpe']:.2f}) | "
              f"net LS Sharpe {o['net_long_short']['sharpe']:+.2f}, deflated {o['deflated_net_long_short']['dsr']:.3f}", flush=True)
    (RUNS / FOL / "ef.json").write_text(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
