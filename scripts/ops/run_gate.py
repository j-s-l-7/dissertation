"""Check that the latest refresh stored data (country_data/quality/run_gate.py). Exit 1 when a layer failed.

    ../venv/bin/python scripts/ops/run_gate.py                     # runs since local midnight
    ../venv/bin/python scripts/ops/run_gate.py --since 2026-12-16T06:00
"""
from __future__ import annotations

import argparse
from datetime import datetime
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from country_data.quality.run_gate import run  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="local time; default: today's midnight")
    a = ap.parse_args()
    local = pd.Timestamp(a.since) if a.since else pd.Timestamp.now().normalize()
    since = local.tz_localize(datetime.now().astimezone().tzinfo).tz_convert("UTC")
    r = run(REPO / "data", since)
    print(f"run gate: {r['status']} ({r['layers_checked']} layers since {local})"
          + (f", cause {r['cause']}" if r["cause"] else ""))
    for f in r["layers_failed"]:
        print(f"  {f['layer']}: {f['reason']} ({f['failed']} failed, {f['network_failed']} connection errors)")
    sys.exit(1 if r["status"] == "fail" else 0)
