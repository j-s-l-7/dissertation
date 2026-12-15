"""C. Reinforcement learning against simple allocation rules (config/dl_prereg.toml [allocation]).

Monthly, long-only, fully invested across the country panel's markets, INR returns, 10 bp per unit of one-way
turnover. Rules: 1/N, inverse 12-month volatility, Ledoit-Wolf minimum variance on 60 months, momentum tilt.
Agents: a linear softmax policy over the graph piece's ranked node features, trained by gradient ascent on net
return (a contextual bandit with a differentiable policy), and PPO (stable-baselines3) as an upper bound; 10 seeds
each, walk-forward by target year Y (train to Dec Y-2, select on Y-1, test on Y), 2005-2023.

    ../dl-env/bin/python scripts/models/dl/rl_alloc.py   ->  data/curated/dl/country/alloc_{returns.parquet,metrics.json}
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dsr import deflated_sharpe, trial_count  # noqa: E402
from graph_ctry import FEATS  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "data" / "curated" / "dl" / "country"
TRIALS = ROOT / "data" / "curated" / "dl" / "trials.jsonl"
COST = 0.001
SMOKE = os.environ.get("DL_SMOKE") == "1"  # one test year, one seed, short PPO, outputs to the scratchpad, no trials
YEARS, SEEDS = (range(2010, 2011), range(1, 2)) if SMOKE else (range(2005, 2024), range(1, 11))
PPO_STEPS = 2_000 if SMOKE else 20_000
OUTD = Path("/private/tmp/claude-501/s/873854726663/scratchpad/dl_smoke") if SMOKE else D
torch.set_num_threads(4)


def load():
    p = pd.read_parquet(D / "panel.parquet")
    p = p.sort_values(["iso3", "month"])
    p["vol_12m"] = p.groupby("iso3")["ret_1m"].transform(lambda s: s.rolling(12, min_periods=12).std())
    p = p.dropna(subset=["ret_next"])
    p = p[p.groupby("month")["iso3"].transform("size") >= 8]
    markets = sorted(p["iso3"].unique())
    months = sorted(p["month"].unique())
    M, N, F = len(months), len(markets), len(FEATS)
    X = np.zeros((M, N, F), "float32")
    R = np.zeros((M, N), "float32")
    mask = np.zeros((M, N), bool)
    mom = np.full((M, N), np.nan)
    vol = np.full((M, N), np.nan)
    mi, ni = {m: i for i, m in enumerate(months)}, {c: j for j, c in enumerate(markets)}
    for m, g in p.groupby("month"):
        i = mi[m]
        ranks = np.stack([(g[f].rank(pct=True) - 0.5).fillna(0.0).to_numpy() for f in FEATS], 1)
        for k, row in enumerate(g.itertuples()):
            j = ni[row.iso3]
            X[i, j], R[i, j], mask[i, j] = ranks[k], row.ret_next, True
            mom[i, j], vol[i, j] = row.mom_12_1, row.vol_12m
    hist = p.pivot(index="month", columns="iso3", values="ret_1m").reindex(index=months, columns=markets)
    ty = np.array([(pd.Timestamp(m) + pd.offsets.MonthEnd(1)).year for m in months])
    return months, markets, X, R, mask, mom, vol, hist, ty


def net_returns(W: np.ndarray, R: np.ndarray) -> np.ndarray:
    """Portfolio net return each month: gross minus COST on every unit traded (buys and sells, each one way)
    against last month's drifted weights; the first month buys from cash."""
    out, prev = np.zeros(len(W)), np.zeros(W.shape[1])
    for t in range(len(W)):
        gross = float(W[t] @ R[t])
        out[t] = gross - COST * np.abs(W[t] - prev).sum()
        drift = W[t] * (1 + R[t])
        prev = drift / drift.sum() if drift.sum() > 0 else W[t]
    return out


def rules(months, mask, mom, vol, hist) -> dict[str, np.ndarray]:
    from scipy.optimize import minimize
    from sklearn.covariance import LedoitWolf
    M, N = mask.shape
    W = {k: np.zeros((M, N)) for k in ("equal", "inverse_vol", "min_variance", "momentum_tilt")}
    for t in range(M):
        a = mask[t]
        W["equal"][t, a] = 1 / a.sum()
        iv = np.where(a & ~np.isnan(vol[t]) & (vol[t] > 0), 1 / np.where(vol[t] > 0, vol[t], 1), 0)
        W["inverse_vol"][t] = iv / iv.sum() if iv.sum() > 0 else W["equal"][t]
        mr = pd.Series(np.where(a, mom[t], np.nan)).rank(pct=True).to_numpy()
        tilt = np.where(a, 1 + np.nan_to_num(mr - 0.5), 0)
        W["momentum_tilt"][t] = tilt / tilt.sum()
        h = hist.iloc[max(0, t - 59): t + 1].loc[:, a]  # 60 months up to formation (returns known by then)
        h = h.loc[:, h.notna().sum() >= 36].fillna(0.0)
        if h.shape[1] >= 3:
            S = LedoitWolf().fit(h.to_numpy()).covariance_
            k = h.shape[1]
            res = minimize(lambda w: w @ S @ w, np.full(k, 1 / k), jac=lambda w: 2 * S @ w, method="SLSQP",
                           bounds=[(0, 1)] * k, constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}])
            cols = [list(hist.columns).index(c) for c in h.columns]
            W["min_variance"][t, cols] = np.clip(res.x, 0, None) / np.clip(res.x, 0, None).sum()
        else:
            W["min_variance"][t] = W["equal"][t]
    return W


def softmax_policy(X, mask, theta):
    logits = X @ theta
    logits = logits.masked_fill(~mask, -1e9)
    return torch.softmax(logits, -1)


def train_bandit(X, R, mask, tr, va, seed):
    g = torch.Generator().manual_seed(seed)
    theta = (torch.randn(X.shape[-1], generator=g) * 0.01).requires_grad_(True)
    opt = torch.optim.Adam([theta], lr=0.02)
    Xt, Rt, Mt = torch.from_numpy(X), torch.from_numpy(R), torch.from_numpy(mask)
    tri, vai = np.where(tr)[0], np.where(va)[0]
    rng = np.random.default_rng(seed)
    best, bad, best_theta, ep = -np.inf, 0, theta.detach().clone(), 0
    for ep in range(400):
        idx = np.sort(rng.choice(tri, size=min(36, len(tri)), replace=False))  # minibatch of months
        W = softmax_policy(Xt[idx], Mt[idx], theta)
        ret = (W * Rt[idx]).sum(-1)
        cost = COST * (W[1:] - W[:-1]).abs().sum(-1)
        loss = -(ret[1:] - cost).mean() + 1e-3 * (theta ** 2).sum()
        opt.zero_grad(); loss.backward(); opt.step()
        if ep % 5 == 0:
            with torch.no_grad():
                Wv = softmax_policy(Xt[vai], Mt[vai], theta).numpy()
            nv = net_returns(Wv, R[vai])
            s = nv.mean() / (nv.std() + 1e-9)
            if s > best + 1e-4:
                best, bad, best_theta = s, 0, theta.detach().clone()
            else:
                bad += 1
                if bad >= 20:
                    break
    return best_theta, best, ep + 1


def train_ppo(X, R, mask, tr, seed, steps=PPO_STEPS):
    import gymnasium as gym
    from stable_baselines3 import PPO
    N, F = X.shape[1], X.shape[2]
    tri = np.where(tr)[0]

    class Env(gym.Env):
        def __init__(self):
            self.observation_space = gym.spaces.Box(-1, 1, (N * F + N,), np.float32)
            self.action_space = gym.spaces.Box(-5, 5, (N,), np.float32)
            self.t, self.prev = 0, np.zeros(N)

        def _obs(self):
            i = tri[self.t]
            return np.concatenate([X[i].ravel(), mask[i].astype("float32")]).astype("float32")

        def reset(self, seed=None, options=None):
            super().reset(seed=seed)
            self.t, self.prev = 0, np.zeros(N)
            return self._obs(), {}

        def step(self, action):
            i = tri[self.t]
            z = np.where(mask[i], action, -1e9)
            w = np.exp(z - z.max()); w /= w.sum()
            r = float(w @ R[i]) - COST * np.abs(w - self.prev).sum()
            d = w * (1 + R[i]); self.prev = d / d.sum()
            self.t += 1
            done = self.t >= len(tri)
            return (self._obs() if not done else np.zeros(N * F + N, "float32")), r, done, False, {}

    model = PPO("MlpPolicy", Env(), seed=seed, n_steps=512, batch_size=128, learning_rate=3e-4, gamma=0.0,
                policy_kwargs={"net_arch": [32, 32]}, verbose=0, device="cpu")
    model.learn(total_timesteps=steps)

    def act(i):
        a, _ = model.predict(np.concatenate([X[i].ravel(), mask[i].astype("float32")]).astype("float32"), deterministic=True)
        z = np.where(mask[i], a, -1e9)
        w = np.exp(z - z.max())
        return w / w.sum()
    return act


def main():
    months, markets, X, R, mask, mom, vol, hist, ty = load()
    test = (ty >= YEARS[0]) & (ty <= YEARS[-1])
    W = rules(months, mask, mom, vol, hist)
    series = {k: net_returns(w, R)[test] for k, w in W.items()}
    agents = {"bandit": {}, "ppo": {}}
    t0 = time.time()
    for seed in SEEDS:
        Wb, Wp = np.zeros_like(R, dtype=float), np.zeros_like(R, dtype=float)
        for y in YEARS:
            tr, va, te = ty <= y - 2, ty == y - 1, ty == y
            theta, vs, eps = train_bandit(X, R, mask, tr, va, seed)
            with torch.no_grad():
                Wb[te] = softmax_policy(torch.from_numpy(X[te]), torch.from_numpy(mask[te]), theta).numpy()
            act = train_ppo(X, R, mask, tr, seed)
            for i in np.where(te)[0]:
                Wp[i] = act(i)
            with (open(os.devnull, "a") if SMOKE else TRIALS.open("a")) as f:
                f.write(json.dumps({"piece": "allocation", "model": "bandit", "test_year": y, "seed": seed,
                                    "val_sharpe_monthly": vs, "epochs": eps}) + "\n")
                f.write(json.dumps({"piece": "allocation", "model": "ppo", "test_year": y, "seed": seed,
                                    "timesteps": PPO_STEPS}) + "\n")
        agents["bandit"][seed] = net_returns(Wb[test], R[test])
        agents["ppo"][seed] = net_returns(Wp[test], R[test])
        print(f"{time.strftime('%H:%M')} allocation seed {seed} done ({time.time() - t0:.0f}s)", flush=True)
    ann = lambda r: float(r.mean() / r.std(ddof=1) * np.sqrt(12))
    res = {"months": int(test.sum()), "rules": {k: {"sharpe": ann(v), "ann_return": float(v.mean() * 12)} for k, v in series.items()}}
    best_rule = max(res["rules"], key=lambda k: res["rules"][k]["sharpe"])
    all_sr = [r.mean() / r.std(ddof=1) for a in agents.values() for r in a.values()]
    var_sr, n = float(np.var(all_sr, ddof=1)), trial_count()
    res["agents"] = {}
    for name, runs in agents.items():
        srs = {s: ann(r) for s, r in runs.items()}
        med_seed = sorted(srs, key=srs.get)[len(srs) // 2]
        d = deflated_sharpe(runs[med_seed], var_sr, n)
        res["agents"][name] = {"sharpe_by_seed": srs, "median_seed_sharpe": srs[med_seed], "deflated": d,
                               "beats_rules": bool(srs[med_seed] > res["rules"][best_rule]["sharpe"] and d["dsr"] > 0.95)}
    res["best_rule"] = best_rule
    out = pd.DataFrame({"month": np.array(months)[test], **{k: v for k, v in series.items()},
                        **{f"{a}_seed{s}": r for a, runs in agents.items() for s, r in runs.items()}})
    OUTD.mkdir(parents=True, exist_ok=True)
    out.to_parquet(OUTD / "alloc_returns.parquet", index=False)
    (OUTD / "alloc_metrics.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
