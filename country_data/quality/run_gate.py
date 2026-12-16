"""Run gate: did the last refresh actually store data? Read after every daily refresh (scripts/ops/run_gate.py).

Each fetch job writes a manifest (data/manifests/<run_id>.json: the series it stored and the ones that failed). The
gate compares each layer's latest run since a cut-off with that layer's previous run. A layer fails when it stored
nothing although it tried, or stored less than half of what its previous run did. When most failures are
connection errors (no DNS, refused, timed out) the cause is the network, not the sources; the supervisor then
retries the refresh once. The result goes to data/curated/run_gate.json, which the viewer reads (GET /api/ops).

Why: on 16 Dec 2026 a refresh ran with no internet and stored nothing in five layers; only reading the logs showed it.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

MIN_SHARE = 0.5  # a layer storing less than this share of its previous run fails
NETWORK = re.compile(r"NameResolutionError|ConnectionError|Max retries exceeded|timed out|ConnectTimeout|"
                     r"Temporary failure in name resolution|Network is unreachable", re.I)


def layer_runs(manifest_dir: Path) -> pd.DataFrame:
    """One row per manifest: selection (layer), start time, series stored, series failed, failures that were
    connection errors."""
    rows = []
    for p in Path(manifest_dir).glob("*.json"):
        try:
            m = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        fails = m.get("failures") or []
        if isinstance(fails, dict):
            fails = list(fails.values())
        net = sum(bool(NETWORK.search(str(f.get("error", f) if isinstance(f, dict) else f))) for f in fails)
        rows.append({"run_id": m.get("run_id", p.stem), "selection": str(m.get("selection")),
                     "started_at": pd.to_datetime(m.get("started_at"), utc=True, errors="coerce"),
                     "stored": len(m.get("series") or []), "failed": len(fails), "network_failed": net})
    return pd.DataFrame(rows, columns=["run_id", "selection", "started_at", "stored", "failed", "network_failed"])


def gate(runs: pd.DataFrame, since: pd.Timestamp, until: pd.Timestamp | None = None) -> dict:
    """Compare each layer's latest run in [since, until) with its latest run before `since`."""
    since = pd.Timestamp(since)
    since = since.tz_localize("UTC") if since.tzinfo is None else since.tz_convert("UTC")
    runs = runs.dropna(subset=["started_at"]).sort_values("started_at")
    now, before = runs[runs["started_at"] >= since], runs[runs["started_at"] < since]
    if until is not None:
        until = pd.Timestamp(until)
        now = now[now["started_at"] < (until.tz_localize("UTC") if until.tzinfo is None else until.tz_convert("UTC"))]
    layers, failed = [], []
    for sel, g in now.groupby("selection"):
        last = g.iloc[-1]
        prev = before[before["selection"] == sel]
        prev_stored = int(prev.iloc[-1]["stored"]) if len(prev) else None
        reason = None
        if last["stored"] == 0 and last["failed"] > 0:
            reason = "stored nothing"
        elif prev_stored and last["stored"] < MIN_SHARE * prev_stored:
            reason = f"stored {int(last['stored'])} against {prev_stored} last time"
        row = {"layer": sel, "stored": int(last["stored"]), "failed": int(last["failed"]),
               "network_failed": int(last["network_failed"]), "previous_stored": prev_stored, "reason": reason}
        layers.append(row)
        if reason:
            failed.append(row)
    n_fail = sum(r["failed"] for r in failed)
    cause = None
    if failed:
        cause = "network" if n_fail and sum(r["network_failed"] for r in failed) / n_fail > 0.5 else "sources"
    return {"since": since.isoformat(), "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "status": "fail" if failed else ("ok" if layers else "no runs"), "cause": cause,
            "layers_checked": len(layers), "layers_failed": failed}


def run(root: Path, since: pd.Timestamp, until: pd.Timestamp | None = None, write: bool = True) -> dict:
    out = gate(layer_runs(Path(root) / "manifests"), since, until)
    if not write:
        return out
    path = Path(root) / "curated" / "run_gate.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    return out
