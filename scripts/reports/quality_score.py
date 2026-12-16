"""Quality % of the stored data (country_data/quality/score.py): seven dimensions from the checks the project already
runs, overall and for the core tier (the series the macro-investing coverage score names).

    ../venv/bin/python scripts/reports/quality_score.py          # table; writes data/curated/quality_score.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from country_data.quality.score import run  # noqa: E402
from track_c_score import ECON, ITEMS  # noqa: E402


def core_codes() -> set[str]:
    """Every series code the coverage score can count (alternatives and fallbacks), not file paths."""
    out: set[str] = set()
    for cells in ITEMS.values():
        for spec in cells.values():
            if isinstance(spec, dict):
                out.update(spec.get("partial_if", []))
            elif isinstance(spec, list):
                out.update(c for g in spec for c in g if "/" not in c)
    return out


if __name__ == "__main__":
    r = run(REPO / "data", REPO, core_codes(), ECON)
    (REPO / "data" / "curated" / "quality_score.json").write_text(json.dumps(r, indent=1, default=str))
    pct = lambda v: "  n/a" if v is None else f"{100 * v:5.1f}%"  # noqa: E731
    print(f"{'dimension':16s} {'weight':>6s} {'all':>7s} {'core':>7s}")
    for k, w in r["weights"].items():
        print(f"{k:16s} {w:6d} {pct(r['dimensions'][k]):>7s} {pct(r['dimensions_core'][k]):>7s}")
    print(f"\nQuality: {100 * r['quality']:.1f}% overall, {100 * r['quality_core']:.1f}% core tier "
          f"({r['core_series']} core series, {r['core_failing']} failing a macro check)")
    print("accuracy checks: " + ", ".join(f"{k} {100 * v:.0f}%" for k, v in r["accuracy_checks"].items()))
    print(f"point in time: {', '.join(e for e, ok in r['point_in_time'].items() if not ok) or 'all economies'} "
          f"{'without vintages' if not all(r['point_in_time'].values()) else 'have vintages'}")
    print(f"known issues: {r['known_issues']}; stale macro series by frequency: {r['stale_by_freq']}")
    print(f"verification last run: {r['verify_as_of']}.  {r['note']}")
    if r["core_failing_codes"]:
        print("core series failing: " + ", ".join(r["core_failing_codes"]))
