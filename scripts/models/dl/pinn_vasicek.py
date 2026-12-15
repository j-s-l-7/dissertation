"""D. Physics-informed network demo (config/dl_prereg.toml [physics]). No predictive claim.

Vasicek zero-coupon bond price P(tau, r) in time to maturity: P_tau = k(theta - r) P_r + 0.5 sigma^2 P_rr - r P,
P(0, r) = 1, for r in [-2%, 15%] and maturities to 10 years. k, theta, sigma come from an AR(1) on the US 3-month
rate, monthly 1990-2023 (lock-box years excluded). The initial condition is built into the network
(P = 1 + tau * net); the two rate boundaries take the closed-form price (a parabolic PDE needs them), which the demo
states openly. Checked against the closed form on a 101 x 101 grid.

DeepXDE-only script: Metal fails on this Mac's GPU, so MPS is reported unavailable before DeepXDE is imported.

    ../dl-env/bin/python scripts/models/dl/pinn_vasicek.py   ->  data/curated/dl/pinn/vasicek.json
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import torch

_mps_orig = torch.backends.mps.is_available


def _no_mps() -> bool:  # before deepxde: it would pick the broken Metal device
    return False


_no_mps.__wrapped__ = getattr(_mps_orig, "__wrapped__", _mps_orig)  # torch._dynamo reads is_available.__wrapped__
torch.backends.mps.is_available = _no_mps
os.environ["DDE_BACKEND"] = "pytorch"
import deepxde as dde  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
SMOKE = os.environ.get("DL_SMOKE") == "1"
OUT = Path("/private/tmp/claude-501/s/873854726663/scratchpad/dl_smoke") if SMOKE else ROOT / "data" / "curated" / "dl" / "pinn"
R_MIN, R_MAX, T_MAX = -0.02, 0.15, 10.0


def vasicek_params() -> dict:
    d = pd.read_parquet(ROOT / "data" / "curated" / "obs" / "rates" / "USA.RATE.3M.parquet")
    s = d.assign(date=pd.to_datetime(d["date"])).set_index("date")["value"].sort_index() / 100
    s = s[(s.index >= "1990-01-01") & (s.index < "2024-01-01")]
    x, y = s.to_numpy()[:-1], s.to_numpy()[1:]
    b, a = np.polyfit(x, y, 1)
    e = y - (a + b * x)
    dt = 1 / 12
    k = -np.log(b) / dt
    return {"k": float(k), "theta": float(a / (1 - b)), "sigma": float(e.std(ddof=2) * np.sqrt(2 * k / (1 - b ** 2))),
            "months": int(len(s)), "ar1_b": float(b)}


def closed_form(tau, r, k, theta, sigma):
    B = (1 - np.exp(-k * tau)) / k
    A = np.exp((theta - sigma ** 2 / (2 * k ** 2)) * (B - tau) - sigma ** 2 * B ** 2 / (4 * k))
    return A * np.exp(-B * r)


def main():
    p = vasicek_params()
    k, th, sg = p["k"], p["theta"], p["sigma"]
    dde.config.set_random_seed(1)
    geom = dde.geometry.GeometryXTime(dde.geometry.Interval(R_MIN, R_MAX), dde.geometry.TimeDomain(0, T_MAX))

    def pde(x, P):
        r = x[:, 0:1]
        P_r = dde.grad.jacobian(P, x, i=0, j=0)
        P_t = dde.grad.jacobian(P, x, i=0, j=1)
        P_rr = dde.grad.hessian(P, x, i=0, j=0)
        return P_t - (k * (th - r) * P_r + 0.5 * sg ** 2 * P_rr - r * P)

    def exact(x):
        return closed_form(x[:, 1:2], x[:, 0:1], k, th, sg)

    bc = dde.icbc.DirichletBC(geom, exact, lambda x, on_b: on_b and not np.isclose(x[1], 0))
    data = dde.data.TimePDE(geom, pde, [bc], num_domain=4000, num_boundary=400, num_test=2000)
    net = dde.nn.FNN([2, 48, 48, 48, 1], "tanh", "Glorot normal")
    net.apply_output_transform(lambda x, y: 1 + x[:, 1:2] * y)  # P(0, r) = 1 exactly
    model = dde.Model(data, net)
    model.compile("adam", lr=1e-3)
    model.train(iterations=300 if SMOKE else 15000, display_every=3000)
    dde.optimizers.config.set_LBFGS_options(maxiter=30 if SMOKE else 5000)  # bounded run time
    model.compile("L-BFGS")
    model.train()
    rr, tt = np.meshgrid(np.linspace(R_MIN, R_MAX, 101), np.linspace(0, T_MAX, 101))
    X = np.column_stack([rr.ravel(), tt.ravel()])
    P_net, P_cf = model.predict(X).ravel(), exact(X).ravel()
    tau = X[:, 1]
    ok = tau >= 0.25
    y_net, y_cf = -np.log(P_net[ok]) / tau[ok], -np.log(P_cf[ok]) / tau[ok]
    res = {**p, "max_abs_price_error": float(np.abs(P_net - P_cf).max()),
           "mean_abs_price_error": float(np.abs(P_net - P_cf).mean()),
           "max_abs_yield_error_bp": float(np.abs(y_net - y_cf).max() * 1e4),
           "mean_abs_yield_error_bp": float(np.abs(y_net - y_cf).mean() * 1e4),
           "grid": "r in [-2%, 15%] x maturity 0-10 years, 101 x 101; yields for maturities >= 3 months",
           "note": "demonstration only; the rate boundaries use the closed-form price"}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "vasicek.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
