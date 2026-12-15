"""Stochastic and regime models of each country's benchmark equity index (local currency), the first build from the
"stochastic models" family of the model plan: volatility clustering (GARCH), asymmetry (GJR), fat tails (Student-t,
Hill tail index) and market regimes (two-state Markov switching).

  python -m country_data regimes

Writes data/curated/regimes/:
  country_volatility.parquet  per country: GARCH(1,1)-t and GJR-GARCH(1,1,1)-t on daily log returns in %:
                              omega, alpha, gamma, beta, nu (t degrees of freedom), persistence, half-life of a
                              volatility shock (days), long-run and latest conditional volatility (annualised),
                              Hill tail index of daily losses (top 2.5% of |returns|), sample dates
  country_regimes.parquet     per country and month: filtered probability of the high-volatility regime
  country_regime_params.parquet  per country: regime means and volatilities (monthly %), expected durations
Caveats: parameters are estimated on each full sample, so the filtered probabilities are point-in-time only in
how they use returns (data up to month t), not in the parameters; an expanding-window refit is the
point-in-time version. Geometric Brownian motion (constant volatility, normal returns) is the null these reject.
"""
from __future__ import annotations

import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd


def out_dir(root: Path) -> Path:
    d = Path(root) / "curated" / "regimes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def hill_tail_index(r: pd.Series, top: float = 0.025) -> float:
    """Hill estimator of the tail exponent of absolute daily returns (about 3 for stocks; normal = infinite)."""
    x = np.sort(np.abs(r.dropna().to_numpy()))[::-1]
    k = max(int(len(x) * top), 10)
    if len(x) <= k + 1 or x[k] <= 0:
        return float("nan")
    return float(1 / np.mean(np.log(x[:k] / x[k])))


def garch(r: pd.Series) -> dict:
    from arch import arch_model
    out = {}
    for name, o in (("garch", 0), ("gjr", 1)):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = arch_model(r, mean="Constant", vol="GARCH", p=1, o=o, q=1, dist="t", rescale=False).fit(disp="off")
        p = res.params
        a, b, g = p.get("alpha[1]", np.nan), p.get("beta[1]", np.nan), p.get("gamma[1]", 0.0)
        pers = a + b + g / 2
        lr = math.sqrt(252 * p["omega"] / (1 - pers)) if pers < 1 else float("nan")
        out.update({f"{name}_omega": p["omega"], f"{name}_alpha": a, f"{name}_beta": b, f"{name}_nu": p.get("nu"),
                    f"{name}_persistence": pers,
                    f"{name}_half_life_days": math.log(0.5) / math.log(pers) if 0 < pers < 1 else float("nan"),
                    f"{name}_longrun_vol_ann": lr / 100,
                    f"{name}_latest_vol_ann": float(res.conditional_volatility.iloc[-1]) * math.sqrt(252) / 100,
                    f"{name}_loglik": res.loglikelihood})
        if o:
            out["gjr_gamma"] = g
    return out


def markov(rm: pd.Series) -> tuple[dict, pd.Series]:
    import statsmodels.api as sm
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        mod = sm.tsa.MarkovRegression(rm, k_regimes=2, trend="c", switching_variance=True)
        res = mod.fit(search_reps=20, disp=False)
    sig = [float(np.sqrt(res.params[f"sigma2[{i}]"])) for i in (0, 1)]
    hi = int(np.argmax(sig))
    lo = 1 - hi
    P = res.regime_transition  # shape (2, 2, 1): P[i, j] = Pr(next = i | now = j)
    stay = [float(P[i, i, 0]) for i in (0, 1)]
    params = {"mean_low": float(res.params[f"const[{lo}]"]), "mean_high": float(res.params[f"const[{hi}]"]),
              "vol_low": sig[lo], "vol_high": sig[hi],
              "duration_low_months": 1 / (1 - stay[lo]) if stay[lo] < 1 else float("inf"),
              "duration_high_months": 1 / (1 - stay[hi]) if stay[hi] < 1 else float("inf"),
              "share_high": float((res.filtered_marginal_probabilities[hi] > 0.5).mean())}
    return params, res.filtered_marginal_probabilities[hi]


def run(root: Path, log=print) -> dict:
    from country_data.equity.prices import drop_non_sessions
    from country_data.app.knowledge import bench_code
    from country_data.core.viewdata import Data
    root = Path(root)
    data = Data(root)
    vol_rows, par_rows, probs = [], [], []
    isos = sorted({spec.country_iso3 for spec in data.catalogue.values() if spec.layer == "indices_broad"})
    for iso3 in isos:
        code = bench_code(data, iso3)
        if not code:
            continue
        try:
            s, _ = data.values(code, False)
        except Exception as e:  # noqa: BLE001
            log(f"{iso3}: no data ({e})")
            continue
        s = pd.Series(s).dropna()
        s.index = pd.DatetimeIndex(s.index)
        s = s[s > 0]
        f = drop_non_sessions(pd.DataFrame({"date": s.index, "v": s.to_numpy()}), iso3)  # e.g. Tel Aviv Fridays
        s = pd.Series(f["v"].to_numpy(), index=pd.DatetimeIndex(f["date"]))
        r = (np.log(s).diff().dropna() * 100)
        r = r[r.abs() < 50]  # obvious data errors (a 50% one-day index move)
        if len(r) < 750:
            continue
        row = {"iso3": iso3, "code": code, "first": r.index.min().date(), "last": r.index.max().date(), "days": len(r),
               "hill_tail_index": hill_tail_index(r), "ann_vol": float(r.std() * math.sqrt(252) / 100)}
        try:
            row.update(garch(r))
        except Exception as e:  # noqa: BLE001
            log(f"{iso3}: GARCH failed ({e})")
        vol_rows.append(row)
        rm = (np.log(s.resample("ME").last()).diff().dropna() * 100)
        last_day = s.index.max()
        if last_day < last_day + pd.offsets.MonthEnd(0):  # drop the unfinished current month
            rm = rm[rm.index < last_day + pd.offsets.MonthEnd(0)]
        if len(rm) >= 60:
            try:
                prm, pr = markov(rm)
                par_rows.append({"iso3": iso3, "code": code, "months": len(rm), **prm})
                probs.append(pd.DataFrame({"iso3": iso3, "month": pr.index, "p_high_vol": pr.to_numpy()}))
            except Exception as e:  # noqa: BLE001
                log(f"{iso3}: Markov switching failed ({e})")
        log(f"{iso3}: {code} {row['first']}..{row['last']} vol {row['ann_vol']:.0%}, tail index {row['hill_tail_index']:.1f}, "
            f"GARCH persistence {row.get('garch_persistence', float('nan')):.3f}")
    out = out_dir(root)
    v = pd.DataFrame(vol_rows)
    v.to_parquet(out / "country_volatility.parquet", index=False)
    pd.DataFrame(par_rows).to_parquet(out / "country_regime_params.parquet", index=False)
    pr = pd.concat(probs, ignore_index=True) if probs else pd.DataFrame(columns=["iso3", "month", "p_high_vol"])
    pr.to_parquet(out / "country_regimes.parquet", index=False)
    log(f"regimes: {len(v)} indices; median tail index {v['hill_tail_index'].median():.2f}, median GARCH persistence "
        f"{v['garch_persistence'].median():.3f}, median GJR asymmetry {v['gjr_gamma'].median():.3f} -> {out}")
    return {"indices": len(v)}
