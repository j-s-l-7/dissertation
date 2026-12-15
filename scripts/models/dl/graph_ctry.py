"""B. Graph network over trade links for the cross-section of country returns (config/dl_prereg.toml [graph]).

Each month is one graph: nodes are the markets with a next-month INR return, node features are ranked across
countries within the month (missing = middle rank), edges are the trade weights known at formation. Models: GCN
(2 layers, 16 units), an MLP with the same features, the GCN with edges shuffled across country pairs each month,
12-1 momentum and zero. Walk-forward by target year Y (2005-2023): train on target months to Dec Y-2, early-stop on
Y-1, test on Y; 10 seeds, predictions averaged over seeds (per-seed results kept).

    ../dl-env/bin/python scripts/models/dl/graph_ctry.py   ->  data/curated/dl/country/graph_{pred.parquet,metrics.json}
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "data" / "curated" / "dl" / "country"
TRIALS = ROOT / "data" / "curated" / "dl" / "trials.jsonl"
SMOKE = os.environ.get("DL_SMOKE") == "1"  # one test year, one seed, outputs to the scratchpad, no trials logged
OUTD = Path("/private/tmp/claude-501/s/873854726663/scratchpad/dl_smoke") if SMOKE else D
FEATS = ["mom_12_1", "ret_1m", "vol_3m", "policy_rate", "yield_10y", "reer", "wui", "gpr", "credit_gap", "dsr", "cpi",
         "gdp_growth", "milex_gdp", "current_account", "scorecard_total"]
YEARS, SEEDS = (range(2010, 2011), range(1, 2)) if SMOKE else (range(2005, 2024), range(1, 11))
torch.set_num_threads(4)


def months_data():
    p = pd.read_parquet(D / "panel.parquet").dropna(subset=["ret_next"])
    e = pd.read_parquet(D / "edges.parquet")
    p = p[p.groupby("month")["iso3"].transform("size") >= 8]
    out = []
    eg = dict(tuple(e.groupby("month")))
    for m, g in p.groupby("month"):
        g = g.reset_index(drop=True)
        n = len(g)
        x = np.stack([(g[f].rank(pct=True) - 0.5).fillna(0.0).to_numpy() for f in FEATS], 1).astype("float32")
        y = (g["ret_next"].rank(pct=True) - 0.5).to_numpy("float32")
        idx = {c: i for i, c in enumerate(g["iso3"])}
        A = np.zeros((n, n), dtype="float32")
        if m in eg:
            for a, b, w in eg[m][["a", "b", "w"]].itertuples(index=False):
                if a in idx and b in idx:
                    A[idx[a], idx[b]] = w
        out.append({"month": m, "target_year": (m + pd.offsets.MonthEnd(1)).year, "iso3": g["iso3"].to_numpy(),
                    "x": torch.from_numpy(x), "y": torch.from_numpy(y), "A": torch.from_numpy(A),
                    "ret": g["ret_next"].to_numpy(), "mom": g["mom_12_1"].to_numpy()})
    return out


def norm_adj(A: torch.Tensor) -> torch.Tensor:
    """Symmetric GCN normalisation of (A + A^T)/2 + I (Kipf and Welling)."""
    S = (A + A.T) / 2 + torch.eye(len(A))
    d = S.sum(1).rsqrt()
    return d[:, None] * S * d[None, :]


class GCN(nn.Module):
    def __init__(self, f):
        super().__init__()
        self.l1, self.l2 = nn.Linear(f, 16), nn.Linear(16, 1)

    def forward(self, x, A):
        h = torch.relu(A @ self.l1(x))
        return (A @ self.l2(h)).squeeze(-1)


class MLP(nn.Module):
    def __init__(self, f):
        super().__init__()
        self.l1, self.l2 = nn.Linear(f, 16), nn.Linear(16, 1)

    def forward(self, x, A=None):
        return self.l2(torch.relu(self.l1(x))).squeeze(-1)


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = pd.Series(a).rank().to_numpy(), pd.Series(b).rank().to_numpy()
    return float(np.corrcoef(ra, rb)[0, 1]) if ra.std() > 0 and rb.std() > 0 else float("nan")


def nw_t(x: np.ndarray, lags: int = 3) -> float:
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n, mu = len(x), x.mean()
    z = x - mu
    v = z @ z / n
    for l in range(1, lags + 1):
        v += 2 * (1 - l / (lags + 1)) * (z[l:] @ z[:-l]) / n
    return float(mu / np.sqrt(v / n))


def fit(kind: str, train, val, seed: int, shuffle_seed: int | None = None):
    torch.manual_seed(seed)
    net = (GCN if kind != "mlp" else MLP)(len(FEATS))
    opt = torch.optim.Adam(net.parameters(), lr=5e-3, weight_decay=1e-4)
    rng = np.random.default_rng(seed)

    def adj(mo, salt):
        A = mo["A"]
        if kind == "gcn_shuffled":  # same weights, country pairs permuted (fixed per month and seed)
            perm = torch.from_numpy(np.random.default_rng([salt, int(mo["month"].timestamp())]).permutation(len(A)))
            A = A[perm][:, perm]
        return norm_adj(A)

    tr_adj = [adj(mo, seed) for mo in train]
    va_adj = [adj(mo, seed) for mo in val]
    best, bad, ep = -np.inf, 0, 0
    state = {k: v.clone() for k, v in net.state_dict().items()}  # kept if validation IC is never defined
    for ep in range(300):
        net.train()
        for i in rng.permutation(len(train)):
            loss = ((net(train[i]["x"], tr_adj[i]) - train[i]["y"]) ** 2).mean()
            opt.zero_grad(); loss.backward(); opt.step()
        net.eval()
        with torch.no_grad():
            ic = np.nanmean([spearman(net(mo["x"], A).numpy(), mo["ret"]) for mo, A in zip(val, va_adj)])
        if ic > best + 1e-4:
            best, bad, state = ic, 0, {k: v.clone() for k, v in net.state_dict().items()}
        else:
            bad += 1
            if bad >= 20:
                break
    net.load_state_dict(state)
    net.eval()
    return net, adj, best, ep + 1


def main():
    months = months_data()
    rows, t0 = [], time.time()
    for y in YEARS:
        train = [m for m in months if m["target_year"] <= y - 2]
        val = [m for m in months if m["target_year"] == y - 1]
        test = [m for m in months if m["target_year"] == y]
        for kind in ("gcn", "mlp", "gcn_shuffled"):
            preds = {i: [] for i in range(len(test))}
            for seed in SEEDS:
                net, adj, vic, eps = fit(kind, train, val, seed)
                with torch.no_grad():
                    for i, mo in enumerate(test):
                        p = net(mo["x"], adj(mo, seed)).numpy()
                        preds[i].append(p)
                        rows.append({"model": kind, "seed": seed, "month": mo["month"], "ic": spearman(p, mo["ret"])})
                with (open(os.devnull, "a") if SMOKE else TRIALS.open("a")) as f:
                    f.write(json.dumps({"piece": "graph", "model": kind, "test_year": y, "seed": seed,
                                        "val_rank_ic": vic, "epochs": eps}) + "\n")
            for i, mo in enumerate(test):
                rows.append({"model": kind, "seed": "ensemble", "month": mo["month"], "ic": spearman(np.mean(preds[i], 0), mo["ret"])})
        for mo in test:
            rows.append({"model": "momentum", "seed": "none", "month": mo["month"], "ic": spearman(mo["mom"], mo["ret"])})
        print(f"{time.strftime('%H:%M')} graph {y}: train {len(train)} months, test {len(test)} ({time.time() - t0:.0f}s)", flush=True)
    r = pd.DataFrame(rows)
    r["seed"] = r["seed"].astype(str)
    OUTD.mkdir(parents=True, exist_ok=True)
    r.to_parquet(OUTD / "graph_pred.parquet", index=False)
    ens = r[r["seed"].isin(["ensemble", "none"])].pivot(index="month", columns="model", values="ic")
    res = {"months": int(len(ens)), "models": {}, "decision": {}}
    for m in ens.columns:
        s = r[(r["model"] == m) & ~r["seed"].isin(["ensemble", "none"])].groupby("seed")["ic"].mean()
        res["models"][m] = {"rank_ic": float(ens[m].mean()), "t_nw": nw_t(ens[m].to_numpy()),
                            "seed_ic_min": float(s.min()) if len(s) else None, "seed_ic_max": float(s.max()) if len(s) else None}
    for b in ("mlp", "gcn_shuffled"):
        d = (ens["gcn"] - ens[b]).to_numpy()
        res["decision"][f"gcn_minus_{b}"] = {"mean": float(np.nanmean(d)), "t_nw": nw_t(d)}
    res["decision"]["gcn_shows_value"] = all(res["decision"][f"gcn_minus_{b}"]["t_nw"] >= 2 for b in ("mlp", "gcn_shuffled"))
    (OUTD / "graph_metrics.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
