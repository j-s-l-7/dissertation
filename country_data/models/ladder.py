"""Stock-level model ladder, run under the pre-registration in config/ml_prereg.toml.

  python -m country_data ml canaries              # leakage and metric checks; run before any real run
  python -m country_data ml run [--models ...] [--years 2000 2023] [--threads 3]

Each run writes data/curated/ml/runs/<run_id>/: predictions.parquet (one row per company-month in the test years,
one column per model), metrics.json (per market and pooled) and manifest.json (pre-registration hash, panel hash,
package versions, seeds, threads, timings). Every fitted configuration is appended to data/curated/ml/trials.jsonl,
because the deflated Sharpe ratio needs the honest number of trials, abandoned ones included.

Rows are dated by their target month (month + 1). For test year Y: train = targets up to December Y-2 (expanding),
validation = targets in Y-1 (tuning and early stopping only), test = targets in Y. Lock-box years and held-out
countries never enter any set here.
"""
from __future__ import annotations

import hashlib
import json
import math
import platform
import time
import tomllib
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir
from country_data.research.scorecard import newey_west_t
from country_data.core import paths

PREREG = paths.CONFIG / "ml_prereg.toml"
MODELS = ["zero", "ols3", "enet", "lgbm", "mlp", "avg"]
VARIANTS = ["lgbm_huber", "enet_stock", "lgbm_stock"]  # amendment 8: follow-ups, secondary to the ladder
RANK_AVGS = {"rank_avg3": ["enet", "lgbm", "mlp"], "rank_avg4": ["ols3", "enet", "lgbm", "mlp"]}  # amendment 8 (c)
OLS3 = ["mom_12_1", "ret_1m", "vol_3m"]
MIN_STOCKS = 50  # per market-month for decile portfolios
CAP_RETURN = 20.0  # +2,000% a month: Tobek's error threshold (amendments 6 and 8)


def prereg() -> dict:
    return tomllib.loads(PREREG.read_text())


def settings(cfg: dict) -> dict:
    """Machine-readable settings from the dated amendments (`sets = {...}`), applied in date order."""
    out = {}
    for am in cfg.get("amendments", []):
        out.update(am.get("sets", {}))
    return out


def features(cfg: dict) -> list[str]:
    f = cfg["features"]
    return f["stock"] + f["market"] + f["country"] + f["global"]


def stock_features(cfg: dict) -> list[str]:
    return list(cfg["features"]["stock"])


def ml_dir(root: Path) -> Path:
    return Path(root) / "curated" / "ml"


def panel_hash(root: Path) -> str:
    h = hashlib.sha256((ml_dir(root) / "panel_meta.json").read_bytes())
    for f in sorted((ml_dir(root) / "panel").glob("*.parquet")):
        st = f.stat()
        h.update(f"{f.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()[:12]


def load(root: Path, cfg: dict, markets: list[str] | None = None) -> pd.DataFrame:
    """The panel without lock-box rows, with the winsorised training target and the illiquidity flag."""
    feats = features(cfg)
    frames = []
    for f in sorted((ml_dir(root) / "panel").glob("*.parquet")):
        if markets and f.stem not in markets:
            continue
        p = pd.read_parquet(f, columns=["symbol", "month", "iso3", "ret_next", *feats])
        p = p[p["ret_next"].notna()]
        ch = pd.read_parquet(equity_dir(root) / "characteristics" / f"{f.stem}.parquet",
                             columns=["symbol", "month", "amihud_3m", "ret_1m"]).rename(
            columns={"amihud_3m": "amihud_raw", "ret_1m": "ret_1m_raw"})
        ch["month"] = pd.to_datetime(ch["month"]).astype("datetime64[ns]")
        frames.append(p.merge(ch, on=["symbol", "month"], how="left"))
    x = pd.concat(frames, ignore_index=True)
    if x.duplicated(["symbol", "month"]).any():
        raise ValueError("panel has duplicate (symbol, month) rows")
    x[feats] = x[feats].astype("float32")
    # Ince and Porter (2006) screen for international return data errors: a monthly return above 300% that reverses
    # in the adjacent month (two-month compound below +50%) is treated as an error. Used for evaluation (`ret_eval`).
    x = x.sort_values(["symbol", "month"])
    after = x.groupby("symbol")["ret_next"].shift(-1).where(
        x.groupby("symbol")["month"].shift(-1) == x["month"] + pd.offsets.MonthEnd(1))
    spike = (x["ret_next"] > 3) & ((((1 + x["ret_next"]) * (1 + x["ret_1m_raw"]) - 1) < 0.5)
                                   | (((1 + x["ret_next"]) * (1 + after) - 1) < 0.5))
    x["ret_eval"] = x["ret_next"].mask(spike)
    x["target_year"] = (x["month"] + pd.offsets.MonthEnd(1)).dt.year.astype("int16")
    if not cfg["lockbox"]["unlock"]:
        x = x[x["target_year"] < cfg["lockbox"]["first_target_year"]]
    lo, hi = cfg["target"]["winsorise"]
    if settings(cfg).get("target_universe") == "screened_tradable":
        # amendment 5: the target exists only where evaluation looks (traded in the last 63 days, Ince-Porter
        # screened), so untradable placeholder prices and reversing spikes never reach a squared-error fit
        base = x["ret_eval"].where(x["amihud_raw"].notna())
        cap = settings(cfg).get("target_max_return")
        if cap is not None:  # amendment 6: monthly returns above the cap are treated as data errors (Tobek 2019)
            base = base.where(base <= cap)
    else:
        base = x["ret_next"]
    g = base.groupby([x["iso3"], x["month"]])
    x["y"] = base.clip(g.transform(lambda s: s.quantile(lo)), g.transform(lambda s: s.quantile(hi)))
    # training target: the cross-sectional part (winsorised return minus its market-month mean), so models learn which
    # stocks beat others rather than the market's month-to-month level; macro inputs can still act as conditioners
    x["y_cs"] = (x["y"] - x.groupby(["iso3", "month"])["y"].transform("mean")).astype("float32")
    # the 30% most illiquid by raw Amihud within market-month; no Amihud (no volume) counts as illiquid
    x["illiquid"] = x.groupby(["iso3", "month"])["amihud_raw"].rank(pct=True).fillna(1.0) > 0.7
    # tradable at formation: some traded volume in the last 63 trading days (stale placeholder prices have none)
    x["tradable"] = x["amihud_raw"].notna()
    x["iso3"] = x["iso3"].astype("category")
    x["symbol"] = x["symbol"].astype("category")
    x = x.drop(columns=["amihud_raw", "ret_1m_raw"])  # only needed for the flags above
    for c in ("ret_next", "ret_eval", "y"):
        x[c] = x[c].astype("float32")
    return x.reset_index(drop=True)


# ---------------------------------------------------------------- metrics

def _rank_ic(df: pd.DataFrame, pred: str, ret: str = "ret_next") -> pd.Series:
    """Spearman correlation of pred and ret within each market-month."""
    d = df[["iso3", "month", pred, ret]].dropna()
    g = d.groupby(["iso3", "month"], observed=True)
    a = g[pred].rank()
    b = g[ret].rank()
    t = pd.DataFrame({"iso3": d["iso3"], "month": d["month"], "a": a, "b": b})
    t["ab"], t["aa"], t["bb"] = t.a * t.b, t.a * t.a, t.b * t.b
    s = t.groupby(["iso3", "month"], observed=True).agg(n=("a", "size"), a=("a", "sum"), b=("b", "sum"),
                                                        ab=("ab", "sum"), aa=("aa", "sum"), bb=("bb", "sum"))
    cov = s.ab - s.a * s.b / s.n
    var = (s.aa - s.a ** 2 / s.n) * (s.bb - s.b ** 2 / s.n)
    ic = cov / np.sqrt(var.where(var > 0))
    return ic[s.n >= 20]


def _decile_ls(df: pd.DataFrame, pred: str, ret: str = "y") -> pd.Series:
    d = df[["iso3", "month", pred, ret]].dropna().rename(columns={ret: "ret_next"})
    g = d.groupby(["iso3", "month"], observed=True)
    n = g[pred].transform("size")
    d = d[n >= MIN_STOCKS]
    q = d.groupby(["iso3", "month"], observed=True)[pred].rank(pct=True)
    top = d[q > 0.9].groupby(["iso3", "month"], observed=True)["ret_next"].mean()
    bot = d[q <= 0.1].groupby(["iso3", "month"], observed=True)["ret_next"].mean()
    return (top - bot).dropna()


def _spreads(root: Path, markets) -> pd.DataFrame:
    """Raw 12-month bid-ask spread estimate per stock-month: Abdi-Ranaldo, else Corwin-Schultz, clipped to [0, 0.5]."""
    parts = []
    for iso3 in markets:
        f = equity_dir(root) / "characteristics" / f"{iso3}.parquet"
        if f.exists():
            c = pd.read_parquet(f, columns=["symbol", "month", "spread_ar_12m", "spread_cs_12m"])
            c["month"] = pd.to_datetime(c["month"]).astype("datetime64[ns]")
            c["spread"] = c["spread_ar_12m"].combine_first(c["spread_cs_12m"]).clip(0, 0.5)
            parts.append(c[["symbol", "month", "spread"]])
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["symbol", "month", "spread"])


def _decile_ls_net(df: pd.DataFrame, pred: str, ret: str = "y") -> pd.Series:
    """Top-minus-bottom decile net of trading costs: each leg pays its replaced fraction times the mean spread of
    its stocks (a replaced name is sold and another bought, about one full spread). Missing spreads count as the
    leg's median."""
    d = df[["iso3", "month", "symbol", pred, ret, "spread"]].dropna(subset=[pred, ret])
    n = d.groupby(["iso3", "month"], observed=True)[pred].transform("size")
    d = d[n >= MIN_STOCKS]
    q = d.groupby(["iso3", "month"], observed=True)[pred].rank(pct=True)
    out = []
    for leg, mask, sign in (("long", q > 0.9, 1), ("short", q <= 0.1, -1)):
        x = d[mask].copy()
        x["spread"] = x["spread"].fillna(x.groupby(["iso3", "month"], observed=True)["spread"].transform("median"))
        g = x.groupby(["iso3", "month"], observed=True)
        r = g[ret].mean() * sign
        members = g["symbol"].agg(lambda s: frozenset(map(str, s)))
        prev = members.groupby(level="iso3", observed=True).shift(1)
        repl = pd.Series([1.0 if not isinstance(p, frozenset) else 1 - len(m & p) / max(len(m), 1)
                          for m, p in zip(members, prev)], index=members.index)
        out.append(r - repl * g["spread"].mean())
    return (out[0] + out[1]).dropna()


def _summ(monthly: pd.Series, annualise: bool) -> dict:
    m = monthly.dropna()
    if len(m) < 12:
        return {"months": int(len(m))}
    out = {"months": int(len(m)), "mean": float(m.mean()), "t_nw": newey_west_t(m, 3)}
    if annualise:
        out.update(ann_mean=float(m.mean() * 12), sharpe=float(m.mean() / m.std() * math.sqrt(12)) if m.std() > 0 else None)
    return out


def _r2(df: pd.DataFrame, pred: str, ret: str) -> float:
    d = df[[pred, ret]].dropna().astype("float64")  # float32 returns summed against float64 errors drift ~1e-8
    den = float((d[ret] ** 2).sum())
    return float(1 - ((d[ret] - d[pred]) ** 2).sum() / den) if den > 0 else float("nan")


def evaluate(pred: pd.DataFrame, models: list[str], spreads: pd.DataFrame | None = None) -> dict:
    """Per model: pooled and per-market rank IC, R2 vs zero (raw, winsorised), decile long-short (all, ex-illiquid),
    and Diebold-Mariano against the zero forecast and the elastic net."""
    out = {}
    pred = pred[pred["tradable"]]
    if spreads is not None and len(spreads):
        pred = pred.assign(symbol=pred["symbol"].astype(str)).merge(spreads, on=["symbol", "month"], how="left")
    pred = pred.assign(ret_capped=pred["ret_eval"].where(pred["ret_eval"] <= CAP_RETURN))  # amendment 8 (d)
    liquid = pred[~pred["illiquid"]]
    for m in models:
        ic = _rank_ic(pred, m, "ret_eval")
        ls, ls_liq = _decile_ls(pred, m), _decile_ls(liquid, m)
        pooled = lambda s: s.groupby(level="month").mean()  # equal weight across markets each month
        res = {"pooled": {"rank_ic": _summ(pooled(ic), False), "r2_raw": _r2(pred, m, "ret_next"),
                          "r2_screened": _r2(pred, m, "ret_eval"), "r2_cross_section": _r2(pred, m, "y_cs"), "decile_ls_screened_raw": _summ(pooled(_decile_ls(pred, m, "ret_eval")), True),
                          "r2_winsorised": _r2(pred, m, "y"), "r2_capped": _r2(pred, m, "ret_capped"),
                          "decile_ls_capped_raw": _summ(pooled(_decile_ls(pred, m, "ret_capped")), True),
                          "decile_ls": _summ(pooled(ls), True), "decile_ls_ex_illiquid": _summ(pooled(ls_liq), True)},
               "markets": {}}
        for iso3 in sorted(pred["iso3"].unique()):
            sub = pred[pred["iso3"] == iso3]
            res["markets"][iso3] = {
                "rank_ic": _summ(ic.xs(iso3, level="iso3") if iso3 in ic.index.get_level_values(0) else pd.Series(dtype=float), False),
                "r2_raw": _r2(sub, m, "ret_next"),
                "decile_ls": _summ(ls.xs(iso3, level="iso3") if iso3 in ls.index.get_level_values(0) else pd.Series(dtype=float), True),
                "decile_ls_ex_illiquid": _summ(ls_liq.xs(iso3, level="iso3") if iso3 in ls_liq.index.get_level_values(0) else pd.Series(dtype=float), True)}
        if "spread" in pred:
            res["pooled"]["decile_ls_net"] = _summ(pooled(_decile_ls_net(pred, m)), True)
            res["pooled"]["decile_ls_net_ex_illiquid"] = _summ(pooled(_decile_ls_net(liquid, m)), True)
        for base in ("zero", "enet"):
            if base in pred and base != m:
                d = ((pred["y_cs"] - pred[base]) ** 2 - (pred["y_cs"] - pred[m]) ** 2).groupby(pred["month"]).mean()
                res["pooled"][f"dm_vs_{base}_t"] = newey_west_t(d, 3)  # positive: m has lower squared error
        out[m] = res
    return out


def add_rank_averages(pred: pd.DataFrame) -> list[str]:
    """Amendment 8 (c): equal-weight average of within-market-month percentile ranks of the member models."""
    made = []
    g = pred.groupby(["iso3", "month"], observed=True)
    for name, members in RANK_AVGS.items():
        if all(c in pred for c in members):
            pred[name] = sum(g[c].rank(pct=True) for c in members) / len(members)
            made.append(name)
    return made


def combine(root: Path, base_run: str, followup_run: str, log=print) -> dict:
    """Evaluate a follow-up run's variants together with a base run's registered models on the same rows
    (amendment 8), plus the rank averages; writes metrics_combined.json in the follow-up run's folder."""
    runs = ml_dir(root) / "runs"
    keys = ["symbol", "month"]
    base = pd.read_parquet(runs / base_run / "predictions.parquet")
    fol = pd.read_parquet(runs / followup_run / "predictions.parquet")
    for d in (base, fol):
        d["month"] = pd.to_datetime(d["month"]).astype("datetime64[ns]")
        d["symbol"] = d["symbol"].astype(str)
    var = [m for m in VARIANTS if m in fol]
    pred = base.merge(fol[keys + var], on=keys, how="inner")
    log(f"combined: {len(base):,} base rows, {len(fol):,} follow-up rows, {len(pred):,} matched")
    models = [m for m in MODELS if m in pred] + var + add_rank_averages(pred)
    metrics = evaluate(pred, models, _spreads(root, sorted(pred["iso3"].astype(str).unique())))
    out = runs / followup_run / "metrics_combined.json"
    out.write_text(json.dumps({"base_run": base_run, "followup_run": followup_run, "metrics": metrics}, indent=1, default=float))
    for m in models:
        if m != "zero":
            pm = metrics[m]["pooled"]
            log(f"{m:10s} rank IC {pm['rank_ic'].get('mean', float('nan')):+.4f} (t {pm['rank_ic'].get('t_nw', float('nan')):.1f})"
                f" | net Sharpe {pm.get('decile_ls_net', {}).get('sharpe') or float('nan'):.2f}")
    log(f"-> {out}")
    return metrics


# ---------------------------------------------------------------- models

def _standardise(tr: pd.DataFrame, cols: list[str], *others: pd.DataFrame) -> list[np.ndarray]:
    mu, sd = tr[cols].mean(), tr[cols].std().replace(0, 1)
    return [((d[cols] - mu) / sd).fillna(0.0).to_numpy("float32") for d in (tr, *others)]


def _val_ic(va: pd.DataFrame, p: np.ndarray) -> float:
    """Validation rank IC; -inf when undefined (constant predictions), so such a configuration never wins."""
    v = va[["iso3", "month", "ret_next"]].copy()
    v["p"] = p
    ic = float(_rank_ic(v, "p").mean())
    return ic if np.isfinite(ic) else float("-inf")


class Trials:
    def __init__(self, root: Path, run_id: str):
        self.path = ml_dir(root) / "trials.jsonl"
        self.run_id = run_id

    def add(self, model: str, year: int, params: dict, val_ic: float, chosen: bool):
        with self.path.open("a") as f:
            f.write(json.dumps({"run": self.run_id, "model": model, "test_year": year, "params": params,
                                "val_rank_ic": val_ic, "chosen": chosen}) + "\n")


def fit_ols3(tr, va, te, trials, year):
    from sklearn.linear_model import HuberRegressor
    s = tr.sample(min(len(tr), 1_000_000), random_state=year)
    m = HuberRegressor(epsilon=1.35, max_iter=200).fit(s[OLS3].to_numpy("float32"), s["y_cs"].to_numpy())
    trials.add("ols3", year, {"epsilon": 1.35}, _val_ic(va, m.predict(va[OLS3].to_numpy("float32"))), True)
    return m.predict(te[OLS3].to_numpy("float32"))


def fit_enet(tr, va, te, feats, trials, year, name="enet"):
    from sklearn.linear_model import ElasticNet
    Xtr, Xva, Xte = _standardise(tr, feats, va, te)
    best = None
    for alpha in (1e-4, 1e-3, 1e-2):
        m = ElasticNet(alpha=alpha, l1_ratio=0.5, max_iter=2000, tol=1e-4).fit(Xtr, tr["y_cs"].to_numpy())
        ic = _val_ic(va, m.predict(Xva))
        trials.add(name, year, {"alpha": alpha, "l1_ratio": 0.5}, ic, False)
        if best is None or ic > best[0]:
            best = (ic, m)
    return best[1].predict(Xte)


def fit_lgbm(tr, va, te, feats, trials, year, threads, name="lgbm", huber_mult: float | None = None):
    """`huber_mult` (amendment 8): Huber loss with threshold huber_mult x the training target's robust scale
    (1.4826 x median absolute deviation), instead of squared error."""
    import lightgbm as lgb
    dtr = lgb.Dataset(tr[feats], tr["y_cs"], free_raw_data=True)
    dva = lgb.Dataset(va[feats], va["y_cs"], reference=dtr)
    loss = {"objective": "regression"}
    if huber_mult is not None:
        y = tr["y_cs"].to_numpy("float64")
        scale = 1.4826 * float(np.median(np.abs(y - np.median(y))))
        loss = {"objective": "huber", "alpha": huber_mult * scale}
    best = None
    for leaves in (15, 63):
        params = {**loss, "learning_rate": 0.05, "num_leaves": leaves, "min_data_in_leaf": 2000,
                  "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0,
                  "num_threads": threads, "verbose": -1, "seed": year}
        m = lgb.train(params, dtr, num_boost_round=1000, valid_sets=[dva],
                      callbacks=[lgb.early_stopping(50, verbose=False)])
        ic = _val_ic(va, m.predict(va[feats], num_iteration=m.best_iteration))
        trials.add(name, year, {"num_leaves": leaves, "trees": m.best_iteration,
                                **({"huber_alpha": round(loss["alpha"], 5)} if "alpha" in loss else {})}, ic, False)
        if best is None or ic > best[0]:
            best = (ic, m)
    return best[1].predict(te[feats], num_iteration=best[1].best_iteration)


def fit_mlp(tr, va, te, feats, trials, year, seeds=(1, 2, 3), max_rows=1_500_000, max_epochs=40, patience=5):
    """32-16-8 ReLU network (Gu, Kelly and Xiu's NN3) with Adam, L2 penalty, early stopping on the validation year,
    and a seed ensemble. Trained on at most `max_rows` training rows (most recent first) to fit a CPU budget."""
    import copy
    import warnings
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.neural_network import MLPRegressor
    s = tr.sort_values("month").tail(max_rows)
    Xtr, Xva, Xte = _standardise(s, feats, va, te)
    ytr, yva = s["y_cs"].to_numpy(), va["y_cs"].to_numpy()
    preds = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        m = MLPRegressor(hidden_layer_sizes=(32, 16, 8), activation="relu", alpha=1e-4, batch_size=10_000,
                         learning_rate_init=1e-3, random_state=seed)
        best, best_loss, bad = None, np.inf, 0
        for epoch in range(max_epochs):
            idx = rng.permutation(len(Xtr))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", ConvergenceWarning)
                m.partial_fit(Xtr[idx], ytr[idx])
            loss = float(np.mean((m.predict(Xva) - yva) ** 2))
            if loss < best_loss - 1e-7:
                best, best_loss, bad = copy.deepcopy(m), loss, 0
            else:
                bad += 1
                if bad >= patience:
                    break
        trials.add("mlp", year, {"seed": seed, "epochs": epoch + 1, "rows": len(Xtr)}, _val_ic(va, best.predict(Xva)), True)
        preds.append(best.predict(Xte))
    return np.mean(preds, axis=0)


# ---------------------------------------------------------------- runs

def _manifest(root, cfg, run_id, extra) -> dict:
    pkgs = {}
    for p in ("numpy", "pandas", "scikit-learn", "lightgbm", "pyarrow"):
        try:
            pkgs[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            pass
    return {"run_id": run_id, "prereg_sha": hashlib.sha256(PREREG.read_bytes()).hexdigest()[:12],
            "panel_hash": panel_hash(root), "python": platform.python_version(), "packages": pkgs,
            "held_out": cfg["held_out"]["countries"], "lockbox_first_target_year": cfg["lockbox"]["first_target_year"],
            **extra}


def _rss_gb() -> float:
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9  # bytes on macOS


def run(root: Path, models: list[str] | None = None, years: tuple[int, int] | None = None, threads: int = 3,
        markets: list[str] | None = None, log=print, resume: str | None = None) -> Path:
    """`resume`: a run id whose predictions.parquet already holds some test years; those years are kept and
    skipped (the run's trials for them are already in trials.jsonl), the rest are fitted."""
    root = Path(root)
    cfg = prereg()
    models = models or MODELS
    feats, sfeats = features(cfg), stock_features(cfg)
    huber_mult = settings(cfg).get("huber_scale_mult", 1.35)
    t0 = time.time()
    x = load(root, cfg, markets)
    held = set(cfg["held_out"]["countries"])
    x = x[~x["iso3"].isin(held)]
    y0 = cfg["split"]["first_test_year"] if not years else years[0]
    y1 = cfg["lockbox"]["first_target_year"] - 1 if not years else years[1]
    run_id = resume or (time.strftime("%Y%m%d-%H%M%S") + "-"
                        + hashlib.sha256(json.dumps([models, y0, y1, markets]).encode()).hexdigest()[:6])
    out = ml_dir(root) / "runs" / run_id
    out.mkdir(parents=True, exist_ok=True)
    trials = Trials(root, run_id)
    parts, timing, done = [], {}, set()
    if resume and (out / "predictions.parquet").exists():
        prev = pd.read_parquet(out / "predictions.parquet")
        prev = prev[[c for c in prev.columns if c in ("symbol", "month", "iso3", "ret_next", "ret_eval", "y", "y_cs",
                                                     "illiquid", "tradable", *models)]]
        done = set((prev["month"] + pd.offsets.MonthEnd(1)).dt.year.unique())
        parts.append(prev)
        log(f"resuming {run_id}: test years already done {sorted(done)}")
    bound = settings(cfg).get("max_abs_target")
    if bound is not None:
        worst = x.groupby("iso3", observed=True)["y_cs"].apply(lambda s: s.abs().max()).sort_values(ascending=False)
        if worst.iloc[0] > bound:
            raise ValueError(f"training target beyond the registered bound {bound}: {worst.head(5).round(1).to_dict()}")
    log(f"run {run_id}: {len(x):,} rows, test years {y0}-{y1}, models {models}")
    for year in range(y0, y1 + 1):
        if year in done:
            continue
        tr, va, te = x[x.target_year <= year - 2], x[x.target_year == year - 1], x[x.target_year == year]
        tr, va = tr[tr["y_cs"].notna()], va[va["y_cs"].notna()]  # rows without a target (amendment 5) are not fitted
        if len(tr) < 50_000 or len(va) < 5_000 or te.empty:
            log(f"{year}: skipped (train {len(tr):,}, validation {len(va):,})")
            continue
        p = te[["symbol", "month", "iso3", "ret_next", "ret_eval", "y", "y_cs", "illiquid", "tradable"]].copy()
        for m in models:
            t = time.time()
            if m == "zero":
                p[m] = 0.0
            elif m == "ols3":
                p[m] = fit_ols3(tr, va, te, trials, year)
            elif m == "enet":
                p[m] = fit_enet(tr, va, te, feats, trials, year)
            elif m == "lgbm":
                p[m] = fit_lgbm(tr, va, te, feats, trials, year, threads)
            elif m == "mlp":
                p[m] = fit_mlp(tr, va, te, feats, trials, year)
            elif m == "lgbm_huber":
                p[m] = fit_lgbm(tr, va, te, feats, trials, year, threads, name=m, huber_mult=huber_mult)
            elif m == "enet_stock":
                p[m] = fit_enet(tr, va, te, sfeats, trials, year, name=m)
            elif m == "lgbm_stock":
                p[m] = fit_lgbm(tr, va, te, sfeats, trials, year, threads, name=m)
            elif m == "avg":
                have = [c for c in ("enet", "lgbm", "mlp") if c in p]
                p[m] = p[have].mean(axis=1) if have else np.nan
            timing.setdefault(m, 0.0)
            timing[m] += time.time() - t
        parts.append(p)
        log(f"{time.strftime('%H:%M')} {year}: train {len(tr):,} / validation {len(va):,} / test {len(te):,} rows; "
            f"peak memory {_rss_gb():.1f} GB; "
            + ", ".join(f"{m} IC {_rank_ic(p, m).mean():+.3f}" for m in models if m != "zero"))
        pd.concat(parts).to_parquet(out / "predictions.parquet", index=False)  # progress survives an interruption
    pred = pd.concat(parts, ignore_index=True)
    pred.to_parquet(out / "predictions.parquet", index=False)
    metrics = evaluate(pred, models, _spreads(root, sorted(pred["iso3"].astype(str).unique())))
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1, default=float))
    (out / "manifest.json").write_text(json.dumps(_manifest(root, cfg, run_id, {
        "models": models, "test_years": [y0, y1], "markets": markets or "all", "threads": threads,
        "seconds": {k: round(v) for k, v in timing.items()}, "total_seconds": round(time.time() - t0)}), indent=1))
    for m in models:
        if m == "zero":
            continue
        pm = metrics[m]["pooled"]
        log(f"{m:5s} rank IC {pm['rank_ic'].get('mean', float('nan')):+.4f} (t {pm['rank_ic'].get('t_nw', float('nan')):.1f})"
            f" | R2 cross-section {pm['r2_cross_section'] * 100:+.2f}% raw {pm['r2_raw'] * 100:+.2f}%"
            f" | decile LS {pm['decile_ls'].get('ann_mean', float('nan')) * 100:+.1f}% a year, Sharpe {pm['decile_ls'].get('sharpe') or float('nan'):.2f}"
            f" | ex-illiquid Sharpe {pm['decile_ls_ex_illiquid'].get('sharpe') or float('nan'):.2f}")
    log(f"-> {out}")
    return out


def canaries(root: Path, log=print) -> bool:
    """Checks that must pass before any real run: unique keys, zero-forecast R2 = 0, shuffled target IC ~ 0, leaked
    target IC ~ 1, and a US momentum-only decile spread that reproduces the stored characteristic portfolio."""
    root = Path(root)
    cfg = prereg()
    x = load(root, cfg)
    x = x[~x["iso3"].isin(set(cfg["held_out"]["countries"]))]
    rng = np.random.default_rng(0)
    p = x[["symbol", "month", "iso3", "ret_next", "ret_eval", "y", "illiquid", "tradable", "mom_12_1"]].copy()
    p["zero"] = 0.0
    p["leak"] = p["ret_next"]
    p["shuffled"] = p.groupby(["iso3", "month"], observed=True)["ret_next"].transform(lambda s: rng.permutation(s.to_numpy()))
    ok = True

    def check(name, cond, detail):
        nonlocal ok
        ok &= bool(cond)
        log(f"{'PASS' if cond else 'FAIL'}  {name}: {detail}")

    check("unique (symbol, month)", not x.duplicated(["symbol", "month"]).any(), f"{len(x):,} rows")
    check("lock-box excluded", x["target_year"].max() < cfg["lockbox"]["first_target_year"], f"last target year {x['target_year'].max()}")
    r2 = _r2(p, "zero", "ret_next")
    check("zero forecast R2 = 0", abs(r2) < 1e-12, f"{r2:.2e}")
    ic_shuf = _rank_ic(p, "shuffled").mean()
    check("shuffled target IC ~ 0", abs(ic_shuf) < 0.005, f"{ic_shuf:+.4f}")
    ic_leak = _rank_ic(p, "leak").mean()
    check("leaked target IC ~ 1", ic_leak > 0.999, f"{ic_leak:.4f}")
    us = p[(p["iso3"] == "USA") & p["tradable"]]
    ls = _decile_ls(us, "mom_12_1").xs("USA", level="iso3")
    ref = pd.read_parquet(equity_dir(root) / "characteristic_portfolios.parquet")
    ref = ref[(ref.iso3 == "USA") & (ref.signal == "mom_12_1")].set_index("month")["ls_ret"]
    ref.index = pd.to_datetime(ref.index)
    best = max(((lag, ls.shift(freq="ME", periods=lag).reindex(ref.index).corr(ref)) for lag in (0, 1)), key=lambda t: t[1])
    # the stored portfolio drops stocks with (full-history, look-ahead) quality flags, so the match is close, not exact
    check("US momentum decile spread matches the stored portfolio", best[1] > 0.9,
          f"correlation {best[1]:.3f} with stored month shifted by {best[0]} (ours: formation month, winsorised returns)")
    bound = settings(cfg).get("max_abs_target")
    if bound is not None:
        worst = x.groupby("iso3", observed=True)["y_cs"].apply(lambda s: s.abs().max()).sort_values(ascending=False)
        check(f"training target within +/-{bound}", worst.iloc[0] <= bound,
              "largest |y_cs| by market: " + ", ".join(f"{k} {v:.1f}" for k, v in worst.head(4).items()))
        n_y = int(x["y_cs"].notna().sum())
        log(f"info  rows with a training target: {n_y:,} of {len(x):,}")
    n_spk = int((x["ret_eval"].isna() & x["ret_next"].notna()).sum())
    log(f"info  Ince-Porter screen removed {n_spk:,} of {len(x):,} target returns from evaluation")
    log("canaries " + ("passed" if ok else "FAILED"))
    return ok


def reevaluate(root: Path, run_id: str, log=print) -> dict:
    """Recompute metrics.json from a run's saved predictions with the current evaluation code (evaluation only)."""
    out = ml_dir(root) / "runs" / run_id
    pred = pd.read_parquet(out / "predictions.parquet")
    pred["month"] = pd.to_datetime(pred["month"]).astype("datetime64[ns]")
    models = [m for m in MODELS + VARIANTS if m in pred]
    metrics = evaluate(pred, models, _spreads(root, sorted(pred["iso3"].astype(str).unique())))
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1, default=float))
    for m in models:
        if m == "zero":
            continue
        pm = metrics[m]["pooled"]
        log(f"{m:5s} rank IC {pm['rank_ic'].get('mean', float('nan')):+.4f} (t {pm['rank_ic'].get('t_nw', float('nan')):.1f})"
            f" | decile LS gross Sharpe {pm['decile_ls'].get('sharpe') or float('nan'):.2f}"
            f" | net Sharpe {pm.get('decile_ls_net', {}).get('sharpe') or float('nan'):.2f}"
            f" | net ex-illiquid Sharpe {pm.get('decile_ls_net_ex_illiquid', {}).get('sharpe') or float('nan'):.2f}")
    return metrics
