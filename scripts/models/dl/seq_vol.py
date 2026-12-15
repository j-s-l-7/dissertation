"""A. Sequence networks against classical volatility models (config/dl_prereg.toml [sequence]).

Target: log realised variance over the next 22 trading days of each market's benchmark index; inputs: the past 66
daily log returns. Walk-forward by test year Y (2005-2023): train on targets ending by 31 Dec Y-2, validate on
targets ending in Y-1, test on origins in Y; no target ends on or after 2024-01-01.
Log forecasts become variance forecasts with a smearing factor (mean of exp(residual) on the validation year), the
same rule for every model.

    ../venv/bin/python   scripts/models/dl/seq_vol.py data        # panel of origins -> data/curated/dl/seq/panel.parquet
    ../venv/bin/python   scripts/models/dl/seq_vol.py baselines   # HAR and GARCH(1,1)-t forecasts
    ../dl-env/bin/python scripts/models/dl/seq_vol.py nets        # LSTM and DLinear, 5 seeds each
    ../venv/bin/python   scripts/models/dl/seq_vol.py eval        # QLIKE, MSE, Diebold-Mariano vs HAR -> metrics.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
OUT = DATA / "curated" / "dl" / "seq"
TRIALS = DATA / "curated" / "dl" / "trials.jsonl"
HELD_OUT = {"MEX", "SAU", "SGP", "SWE"}
LOCK = pd.Timestamp("2024-01-01")
LOOK, H, EPS = 66, 22, 1e-8
YEARS = range(2005, 2024)
SEEDS = range(1, 6)


def log_trial(**kw):
    TRIALS.parent.mkdir(parents=True, exist_ok=True)
    with TRIALS.open("a") as f:
        f.write(json.dumps({"piece": "sequence", **kw}) + "\n")


def benchmarks() -> list[tuple[str, str]]:
    v = pd.read_parquet(DATA / "curated" / "regimes" / "country_volatility.parquet", columns=["iso3", "code"])
    return [(i, c) for i, c in zip(v["iso3"], v["code"]) if i not in HELD_OUT and i != "EMU"]


def returns(iso3: str, code: str) -> pd.Series:
    d = pd.read_parquet(DATA / "curated" / "obs" / "indices_broad" / f"{code}.parquet", columns=["date", "value"])
    s = d.assign(date=pd.to_datetime(d["date"])).set_index("date")["value"].sort_index()
    s = s[(s > 0) & (s.index.weekday < 5)]
    if iso3 == "ISR":  # Tel Aviv traded Sunday-Thursday until 2026-01-05; the file repeats closes on those Fridays
        s = s[~((s.index.weekday == 4) & (s.index < pd.Timestamp("2026-01-05")))]
    s = s[~s.index.duplicated()]
    return np.log(s).diff().dropna()


def build_panel() -> pd.DataFrame:
    rows = []
    for iso3, code in benchmarks():
        r = returns(iso3, code)
        v = r.to_numpy()
        dates = r.index
        sq = v ** 2
        csum = np.concatenate([[0.0], np.cumsum(sq)])
        for t in range(LOOK - 1, len(v) - H):
            end = dates[t + H]
            if end >= LOCK:
                break
            rv = csum[t + 1 + H] - csum[t + 1]
            rows.append((iso3, dates[t], end, np.log(rv + EPS), v[t - LOOK + 1: t + 1].astype("float32")))
    p = pd.DataFrame(rows, columns=["iso3", "date", "target_end", "y", "seq"])
    OUT.mkdir(parents=True, exist_ok=True)
    seq = np.stack(p.pop("seq").to_numpy())
    np.save(OUT / "seq.npy", seq)
    p.to_parquet(OUT / "panel.parquet", index=False)
    print(f"panel: {len(p):,} origins, {p['iso3'].nunique()} markets, {p['date'].min().date()} to {p['date'].max().date()}")
    return p


def splits(p: pd.DataFrame, y: int):
    tr = p["target_end"] <= pd.Timestamp(f"{y - 2}-12-31")
    va = (p["target_end"] > pd.Timestamp(f"{y - 2}-12-31")) & (p["target_end"] <= pd.Timestamp(f"{y - 1}-12-31"))
    te = p["date"].dt.year == y
    return tr.to_numpy(), va.to_numpy(), te.to_numpy()


def har_x(seq: np.ndarray) -> np.ndarray:
    sq = seq.astype("float64") ** 2
    return np.column_stack([np.ones(len(sq)), np.log(sq[:, -1] + EPS), np.log(sq[:, -5:].mean(1) + EPS),
                            np.log(sq[:, -22:].mean(1) + EPS)])


def baselines():
    from arch import arch_model
    p = pd.read_parquet(OUT / "panel.parquet")
    seq = np.load(OUT / "seq.npy")
    X = har_x(seq)
    out = []
    for y in YEARS:
        tr, va, te = splits(p, y)
        for iso3 in sorted(p["iso3"].unique()):
            m = (p["iso3"] == iso3).to_numpy()
            if (tr & m).sum() < 500 or (te & m).sum() == 0:
                continue
            # HAR in logs, OLS per market
            b, *_ = np.linalg.lstsq(X[tr & m], p.loc[tr & m, "y"].to_numpy(), rcond=None)
            har_te, har_va = X[te & m] @ b, X[va & m] @ b
            smear = float(np.mean(np.exp(p.loc[va & m, "y"].to_numpy() - har_va))) if (va & m).any() else 1.0
            # GARCH(1,1)-t on daily returns up to 31 Dec Y-2, filtered forward with fixed parameters
            r = returns(iso3, dict(benchmarks())[iso3]) * 100
            fit_r = r[r.index <= pd.Timestamp(f"{y - 2}-12-31")]
            g = arch_model(fit_r, mean="Constant", vol="GARCH", p=1, q=1, dist="t").fit(disp="off")
            full = arch_model(r[r.index <= pd.Timestamp(f"{y}-12-31")], mean="Constant", vol="GARCH", p=1, q=1, dist="t")
            cv = full.fix(g.params).conditional_volatility ** 2  # sigma^2_t given returns to t-1
            om, al, be = g.params["omega"], g.params["alpha[1]"], g.params["beta[1]"]
            pers = al + be
            mu = g.params["mu"]
            resid2 = (r - mu) ** 2
            nxt = om + al * resid2 + be * cv  # sigma^2_{t+1} given returns to t
            lr = om / (1 - pers) if pers < 1 else nxt
            hsum = sum(lr + pers ** (h - 1) * (nxt - lr) for h in range(1, H + 1)) / 1e4  # percent^2 -> fraction^2
            dates = p.loc[te & m, "date"]
            gvar = hsum.reindex(dates).to_numpy()
            log_trial(model="har", test_year=y, iso3=iso3, seed=None, params={"coef": [round(x, 4) for x in b]})
            log_trial(model="garch", test_year=y, iso3=iso3, seed=None, params={k: round(float(v), 5) for k, v in g.params.items()})
            out.append(pd.DataFrame({"iso3": iso3, "date": dates.to_numpy(), "har": np.exp(har_te) * smear, "garch": gvar}))
        print(f"{time.strftime('%H:%M')} baselines {y}", flush=True)
    pd.concat(out).to_parquet(OUT / "pred_baselines.parquet", index=False)


def nets():
    import torch
    import torch.nn as nn
    torch.set_num_threads(4)
    p = pd.read_parquet(OUT / "panel.parquet")
    seq = np.load(OUT / "seq.npy")
    Xall = np.stack([seq * 100, np.log(seq.astype("float64") ** 2 + EPS)], -1).astype("float32")  # (n, 66, 2)
    yall = p["y"].to_numpy("float32")

    class LSTM(nn.Module):
        def __init__(self):
            super().__init__()
            self.rnn = nn.LSTM(2, 32, batch_first=True)
            self.head = nn.Linear(32, 1)

        def forward(self, x):
            return self.head(self.rnn(x)[0][:, -1]).squeeze(-1)

    class DLinear(nn.Module):  # Zeng et al. (2023): moving-average trend + remainder, one linear map each
        def __init__(self, k=25):
            super().__init__()
            self.k = k
            self.trend, self.rem = nn.Linear(LOOK, 1), nn.Linear(LOOK, 1)

        def forward(self, x):
            z = x[:, :, 1]  # log squared returns
            pad = torch.cat([z[:, :1].repeat(1, (self.k - 1) // 2), z, z[:, -1:].repeat(1, self.k // 2)], 1)
            tr = pad.unfold(1, self.k, 1).mean(-1)
            return (self.trend(tr) + self.rem(z - tr)).squeeze(-1)

    out = []
    for y in YEARS:
        tr, va, te = splits(p, y)
        mu, sd = Xall[tr].reshape(-1, 2).mean(0), Xall[tr].reshape(-1, 2).std(0) + 1e-6
        ym = float(yall[tr].mean())
        f = lambda X: torch.from_numpy((X - mu) / sd)
        Xtr, Xva, Xte = f(Xall[tr]), f(Xall[va]), f(Xall[te])
        ytr, yva = torch.from_numpy(yall[tr] - ym), torch.from_numpy(yall[va] - ym)
        res = {"iso3": p.loc[te, "iso3"].to_numpy(), "date": p.loc[te, "date"].to_numpy()}
        for name, cls in (("lstm", LSTM), ("dlinear", DLinear)):
            preds_te, preds_va = [], []
            for seed in SEEDS:
                torch.manual_seed(seed)
                net = cls()
                opt = torch.optim.Adam(net.parameters(), lr=1e-3)
                best, bad, ep = np.inf, 0, 0
                best_state = {k: v.clone() for k, v in net.state_dict().items()}  # kept if validation never improves
                g = torch.Generator().manual_seed(seed)
                for ep in range(30):
                    net.train()
                    perm = torch.randperm(len(Xtr), generator=g)
                    for i in range(0, len(perm), 512):
                        idx = perm[i:i + 512]
                        loss = ((net(Xtr[idx]) - ytr[idx]) ** 2).mean()
                        opt.zero_grad(); loss.backward(); opt.step()
                    net.eval()
                    with torch.no_grad():
                        vl = float(((net(Xva) - yva) ** 2).mean())
                    if vl < best - 1e-5:
                        best, bad, best_state = vl, 0, {k: v.clone() for k, v in net.state_dict().items()}
                    else:
                        bad += 1
                        if bad >= 3:
                            break
                net.load_state_dict(best_state)
                net.eval()
                with torch.no_grad():
                    preds_te.append(net(Xte).numpy() + ym)
                    preds_va.append(net(Xva).numpy() + ym)
                log_trial(model=name, test_year=y, iso3=None, seed=seed, params={"epochs": ep + 1}, val_mse=best)
            pte, pva = np.mean(preds_te, 0), np.mean(preds_va, 0)
            smear = pd.Series(np.exp(yall[va] - pva)).groupby(p.loc[va, "iso3"].to_numpy()).mean()
            res[name] = np.exp(pte) * pd.Series(res["iso3"]).map(smear).fillna(1.0).to_numpy()
            res[f"{name}_seed_sd"] = np.std(preds_te, 0)
        out.append(pd.DataFrame(res))
        print(f"{time.strftime('%H:%M')} nets {y}: train {tr.sum():,} / val {va.sum():,} / test {te.sum():,}", flush=True)
    pd.concat(out).to_parquet(OUT / "pred_nets.parquet", index=False)


def evaluate():
    p = pd.read_parquet(OUT / "panel.parquet", columns=["iso3", "date", "y"])
    b = pd.read_parquet(OUT / "pred_baselines.parquet")
    n = pd.read_parquet(OUT / "pred_nets.parquet")
    d = p.merge(b, on=["iso3", "date"]).merge(n, on=["iso3", "date"])
    rv = np.exp(d["y"])
    models = ["har", "garch", "lstm", "dlinear"]
    for m in models:
        ratio = rv / d[m]
        d[f"ql_{m}"] = ratio - np.log(ratio) - 1
        d[f"se_{m}"] = (d["y"] - np.log(d[m])) ** 2

    res = {"markets": {}, "pooled": {}}
    for iso3, g in d.groupby("iso3"):
        r = {"days": int(len(g))}
        for m in models:
            r[m] = {"qlike": float(g[f"ql_{m}"].mean()), "mse_log": float(g[f"se_{m}"].mean())}
        for m in ("garch", "lstm", "dlinear"):
            diff = (g["ql_har"] - g[f"ql_{m}"]).to_numpy()  # positive: m has lower QLIKE than HAR
            t = float(diff.mean() / np.sqrt(_nw_var(diff, 22) / len(diff))) if len(diff) > 50 else float("nan")
            r[m]["dm_t_vs_har"] = t
        res["markets"][iso3] = r
    for m in models:
        res["pooled"][m] = {"qlike": float(d[f"ql_{m}"].mean()), "mse_log": float(d[f"se_{m}"].mean())}
    from math import erf, sqrt
    for m in ("garch", "lstm", "dlinear"):
        wins = sum(1 for r in res["markets"].values()
                   if r[m]["qlike"] < r["har"]["qlike"] and 0.5 * (1 - erf(r[m]["dm_t_vs_har"] / sqrt(2))) < 0.025)
        res["pooled"][m]["markets_beating_har_dm_p05"] = f"{wins} of {len(res['markets'])}"  # two-sided p < 0.05, lower QLIKE
    (OUT / "metrics.json").write_text(json.dumps(res, indent=1))
    for m in models:
        print(m, res["pooled"][m])


def _nw_var(x: np.ndarray, lags: int) -> float:
    x = x - x.mean()
    n = len(x)
    v = x @ x / n
    for l in range(1, lags + 1):
        v += 2 * (1 - l / (lags + 1)) * (x[l:] @ x[:-l]) / n
    return float(v)


if __name__ == "__main__":
    {"data": build_panel, "baselines": baselines, "nets": nets, "eval": evaluate}[sys.argv[1]]()
