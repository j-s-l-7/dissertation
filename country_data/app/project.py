"""The project at a glance, for the viewer's Project page (GET /api/project): what is in the database, what refreshes
it, how the local assistant scored, where the newsletter stands, which research reports exist and which decisions are
open. Everything is read from files the system already writes; nothing here computes data. The one-paragraph summary
and the open decisions are kept by hand in config/project.toml.
"""
from __future__ import annotations

import json
import subprocess
import time
import tomllib
from datetime import datetime
from pathlib import Path

from country_data.core import paths

CONDITIONS = {"adapter": "Trained (Resurrection AI)", "fewshot": "Untrained, shown examples",
              "full": "Untrained, full instructions", "compact": "Untrained, short prompt"}
SETS = {"handwritten": "70 handwritten questions", "eval_templates": "200 new phrasings",
        "eval_entities": "200 new names"}


def _json(p: Path):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def _state(p: Path) -> dict:
    """The supervisor's state file: the last value of each key."""
    out = {}
    try:
        for line in p.read_text().splitlines():
            k, _, v = line.partition("=")
            if k:
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def _git(repo: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _mtime(p: Path) -> str | None:
    return datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes") if p.exists() else None


def overview(data: Path = paths.DATA, repo: Path = paths.REPO) -> dict:
    cur = data / "curated"
    inv = _json(cur / "inventory.json") or {}
    cov, qual, gate = _json(cur / "track_c_score.json") or {}, _json(cur / "quality_score.json") or {}, \
        _json(cur / "run_gate.json") or {}
    st = _state(data / "logs" / "supervisor.state")
    hb = data / "logs" / "supervisor.heartbeat"
    pause = int(st.get("retry_after") or 0)
    series, companies, filings = inv.get("series", {}), inv.get("companies", {}), inv.get("filings", {})
    sec = filings.get("USA (SEC EDGAR)", {})

    mdir = cur / "dl" / "slm" / "Qwen3-0.6B"
    train, ev = _json(mdir / "train.json") or {}, _json(mdir / "eval.json") or {}
    scores = [{"condition": CONDITIONS.get(c, c), "trained": c == "adapter", "set": SETS.get(s, s), "n": v.get("n"),
               "full": v.get("full"), "tool": v.get("name"), "json": v.get("json_valid")}
              for c in CONDITIONS for s, v in ev.get(c, {}).items()]
    try:
        from country_data.app.local_chat import local_status
        serving = bool(local_status())
    except Exception:
        serving = False

    issues = sorted((data / "newsletter").glob("????-??-??/status.json"))
    latest = _json(issues[-1]) if issues else None
    try:
        with open(repo / "config" / "newsletter.toml", "rb") as f:
            ncfg = tomllib.load(f)
    except OSError:
        ncfg = {}
    job_on = bool(_git(repo, "ls-tree", "--name-only", "origin/main", ".github/workflows/nishkarsh.yml"))
    try:
        with open(repo / "config" / "project.toml", "rb") as f:
            pcfg = tomllib.load(f)
    except OSError:
        pcfg = {}
    reports_dir = repo.parent / "reports"
    reports = [{"title": p.stem, "updated": _mtime(p), "path": str(p)}
               for p in sorted(reports_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)]

    return {
        "as_of": datetime.now().isoformat(timespec="minutes"),
        "summary": pcfg.get("summary", ""),
        "database": {"as_of": inv.get("as_of"), "series": series.get("series"), "values": series.get("observations"),
                     "economies": series.get("economies"), "first_date": series.get("first_date"),
                     "companies": companies.get("companies_with_price_files"), "markets": companies.get("markets"),
                     "price_rows": companies.get("daily_price_rows"), "report_facts": sec.get("xbrl_facts"),
                     "earnings_texts": sec.get("earnings_release_texts_8k"),
                     "coverage": cov.get("share"), "coverage_as_of": cov.get("as_of"),
                     "quality": qual.get("quality"), "quality_as_of": qual.get("as_of")},
        "refresh": {"last_daily": st.get("daily"), "last_weekly": st.get("weekly"),
                    "paused_until": datetime.fromtimestamp(pause).isoformat(timespec="minutes") if pause > time.time() else None,
                    "heartbeat_age_s": round(time.time() - hb.stat().st_mtime) if hb.exists() else None,
                    "gate": gate.get("status"), "gate_cause": gate.get("cause")},
        "model": {"name": "Resurrection AI", "base": train.get("model"), "trained_at": _mtime(mdir / "adapter.pt"),
                  "examples": train.get("examples"), "steps": train.get("steps"), "hours": train.get("full_run_hours"),
                  "scores": scores, "serving": serving},
        "newsletter": {"name": ncfg.get("name"), "web": ncfg.get("web_base"), "go_live": str(ncfg.get("go_live", "")),
                       "languages": ncfg.get("languages", ["en"]), "weekly_job_on": job_on,
                       "issues_built": len(issues),
                       "latest": {k: latest.get(k) for k in ("date", "number", "subject", "url", "errors", "held")}
                       if latest else None},
        "code": {"branch": _git(repo, "branch", "--show-current"),
                 "commit": _git(repo, "log", "-1", "--format=%h %s"), "committed": _git(repo, "log", "-1", "--format=%cs"),
                 "pushed": bool(_git(repo, "branch", "-r", "--contains", "HEAD"))},
        "reports": reports,
        "decisions": pcfg.get("decision", []),
    }
