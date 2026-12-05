"""Deflated Sharpe ratio (Bailey and Lopez de Prado 2014, "The Deflated Sharpe Ratio", Journal of Portfolio
Management 40(5)). Shared by the allocation tests and amendment 8 (f). Pure Python/numpy."""
from __future__ import annotations

import json
import math
from pathlib import Path
from statistics import NormalDist

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
EULER = 0.5772156649015329
N01 = NormalDist()


REGISTRIES = {"ml": ROOT / "data/curated/ml/trials.jsonl", "dl": ROOT / "data/curated/dl/trials.jsonl"}


def trial_count(registries: tuple[str, ...] = ("ml", "dl")) -> int:
    """Logged configurations in the named registries: amendment 8 (f) counts the ladder registry ("ml") only;
    config/dl_prereg.toml counts both."""
    n = 0
    for p in (REGISTRIES[r] for r in registries):
        if p.exists():
            n += sum(1 for line in p.open() if line.strip())
    return n


def expected_max_sr(var_sr: float, n_trials: int) -> float:
    """SR0: the expected maximum of n_trials Sharpe ratios with variance var_sr under the null of no skill."""
    if n_trials < 2 or var_sr <= 0:
        return 0.0
    return math.sqrt(var_sr) * ((1 - EULER) * N01.inv_cdf(1 - 1 / n_trials)
                                + EULER * N01.inv_cdf(1 - 1 / (n_trials * math.e)))


def deflated_sharpe(returns: np.ndarray, var_sr: float, n_trials: int) -> dict:
    """Probability that the true Sharpe ratio exceeds SR0, from per-period returns (Sharpe in per-period units)."""
    r = np.asarray(returns, float)
    r = r[~np.isnan(r)]
    t = len(r)
    sr = r.mean() / r.std(ddof=1)
    z = (r - r.mean()) / r.std(ddof=0)
    skew, kurt = float((z ** 3).mean()), float((z ** 4).mean())
    sr0 = expected_max_sr(var_sr, n_trials)
    den = math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4 * sr ** 2))
    return {"sr_period": float(sr), "sr0_period": sr0, "periods": t, "skew": skew, "kurtosis": kurt,
            "n_trials": n_trials, "dsr": N01.cdf((sr - sr0) * math.sqrt(t - 1) / den)}


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    print(json.dumps(deflated_sharpe(rng.normal(0.01, 0.04, 228), var_sr=0.002, n_trials=trial_count()), indent=1))
