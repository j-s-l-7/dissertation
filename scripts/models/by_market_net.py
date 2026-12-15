"""Per-market decile long-short of a finished model-ladder run, gross and net of trading costs (evaluation only).

metrics.json gives net-of-cost figures only pooled across markets. This adds them by market, with the same code
(ml_models._decile_ls, _decile_ls_net, _spreads) on the winsorised return y. It also reports, as a labelled
robustness check that is NOT pre-registered, the gross long-short on screened raw returns with returns above
+2,000% a month dropped (the training-target cap of amendment 6), because the screened raw returns still hold
non-reversing data errors (see config/known_issues.toml).

    ../venv/bin/python scripts/models/by_market_net.py <run_id>   ->   data/curated/ml/runs/<run_id>/by_market.json
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from country_data.models.ladder import _decile_ls, _decile_ls_net, _spreads, _summ  # noqa: E402

ROOT = Path(__file__).resolve().parents[2] / "data"
CAP = 20.0


def main(run_id: str) -> None:
    run = ROOT / "curated" / "ml" / "runs" / run_id
    pred = pd.read_parquet(run / "predictions.parquet")
    pred["month"] = pd.to_datetime(pred["month"]).astype("datetime64[ns]")
    pred = pred[pred["tradable"]]
    pred = pred.assign(symbol=pred["symbol"].astype(str)).merge(
        _spreads(ROOT, sorted(pred["iso3"].astype(str).unique())), on=["symbol", "month"], how="left")
    pred["ret_capped"] = pred["ret_eval"].where(pred["ret_eval"] <= CAP)
    liquid = pred[~pred["illiquid"]]
    models = [m for m in ("ols3", "enet", "lgbm", "mlp", "avg") if m in pred]
    out = {"run_id": run_id, "return": "y (winsorised within market-month) unless named",
           "robustness_not_preregistered": f"gross_capped: screened raw return, rows above +{CAP * 100:,.0f}% dropped",
           "spread_coverage": float(pred["spread"].notna().mean()), "models": {}}
    for m in models:
        series = {"gross": _decile_ls(pred, m), "net": _decile_ls_net(pred, m),
                  "net_ex_illiquid": _decile_ls_net(liquid, m), "gross_capped": _decile_ls(pred, m, "ret_capped")}
        res = {}
        for iso3 in sorted(pred["iso3"].astype(str).unique()):
            res[iso3] = {k: _summ(s.xs(iso3, level="iso3") if iso3 in s.index.get_level_values(0)
                                  else pd.Series(dtype=float), True) for k, s in series.items()}
        res["pooled"] = {k: _summ(s.groupby(level="month").mean(), True) for k, s in series.items()}
        out["models"][m] = res
        p = res["pooled"]
        print(f"{m:5s} pooled Sharpe gross {p['gross'].get('sharpe') or float('nan'):.2f} | net "
              f"{p['net'].get('sharpe') or float('nan'):.2f} | net ex-illiquid {p['net_ex_illiquid'].get('sharpe') or float('nan'):.2f}"
              f" | gross capped raw {p['gross_capped'].get('sharpe') or float('nan'):.2f}", flush=True)
    (run / "by_market.json").write_text(json.dumps(out, indent=1, default=float))
    print(f"-> {run / 'by_market.json'}")


if __name__ == "__main__":
    main(sys.argv[1])
