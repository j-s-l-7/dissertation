"""Viewer API (FastAPI, same shape as the Rebirth Assistant backend: routes under /api, CORS for the
Next.js frontend). Local only: `python -m country_data serve` binds 127.0.0.1.

  GET  /api/health                        ok only if the catalogue loads and classifies; code version
  GET  /api/ops                           last refresh gate, supervisor heartbeat, quality and coverage scores
  GET  /api/project                       the project at a glance (country_data/app/project.py), for the Project page
  GET  /api/candidates                    the owner's market shortlist with each market's data quantity and quality
  GET  /api/jumps/{iso3}                  a market's large price jumps: real or error, the evidence, the likely reason
  GET  /api/meta                          series metadata, ranked countries, stages
  GET  /api/obs?codes=A,B&inr=true        observations, optionally converted to INR (max 8 series)
  GET  /api/profile/{iso3}                latest value of every series of a country + text layers
  GET  /api/export.csv?codes=A,B&inr=true wide CSV of the selected series
  POST /api/reload                        re-read the store after a scraper run
  GET  /api/companies?iso3=&sector=...     company list with filters, sorted, paged
  GET  /api/companies/facets?iso3=...      counts per filter value under the other active filters
  GET  /api/company/{symbol}/prices?inr=   daily close, adjusted close and volume of one company
  GET  /api/coverage                       per market: listed, primary common, with prices, rows, earliest
  GET  /api/markets/heatmap?window=1y&stat=median&ccy=inr   country x sector trailing returns (equal weight/median)
  GET  /api/markets/index?iso3=&sector=    monthly bottom-up index for one market x sector
  GET  /api/verify                         verification summary (python -m country_data verify)
  GET  /api/company/{symbol}/financials    SEC annual figures (US-listed companies, as first filed)
  GET  /api/chat/status                    which mode answers: Claude (API key set), local model, or none
  POST /api/chat                           {session_id?, message, context?} -> server-sent events (see chat.py)
  POST /api/chat/reset                     {session_id} forget a conversation
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import time
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from country_data.core import taxonomy
from country_data.core.catalogue import STAGES, load_countries, ranked
from country_data.app.company_browser import Companies, Financials, Markets, parse_ranges
from country_data.core.viewdata import Data, _clean
from country_data.core import paths

DATA_DIR = Path(os.environ.get("COUNTRY_DATA_DIR", paths.DATA))
STARTED = time.strftime("%Y-%m-%dT%H:%M:%S")


def _code_version() -> str:
    """The commit this process loaded (plus "+changes" when the working tree differs), read once at start."""
    try:
        sha = subprocess.run(["git", "-C", str(paths.REPO), "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(paths.REPO), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return f"{sha}{'+changes' if dirty else ''}" or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


CODE_VERSION = _code_version()
CORS = os.environ.get("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")

app = FastAPI(title="Dissertation data viewer API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in CORS.split(",") if o.strip()],
                   allow_methods=["GET", "POST"], allow_headers=["*"])
_state: dict[str, Data] = {}


def data() -> Data:
    if "d" not in _state:
        _state["d"] = Data(DATA_DIR)
    return _state["d"]


def companies() -> Companies:
    if "c" not in _state:
        _state["c"] = Companies(DATA_DIR)
    return _state["c"]


def markets() -> Markets:
    if "m" not in _state:
        _state["m"] = Markets(DATA_DIR)
    return _state["m"]


def financials() -> Financials:
    if "f" not in _state:
        _state["f"] = Financials(DATA_DIR)
    return _state["f"]


def _known(code: str) -> bool:
    if code.startswith("EQ:"):  # a company: EQ:<Yahoo symbol>
        bs = companies().by_symbol
        return bs is not None and code[3:] in bs.index
    return code in data().codes


def _values(code: str, inr: bool) -> tuple[pd.Series, str]:
    """A series or a company's adjusted close (dividends and splits), optionally in INR."""
    if code.startswith("EQ:"):
        out = companies().prices(code[3:], data() if inr else None)
        if out is None:
            raise HTTPException(404, f"no prices stored for {code[3:]}")
        idx = pd.to_datetime(out["dates"])
        return pd.Series(out["adj_close"], index=idx), out["unit"]
    return data().values(code, inr)


def _codes(codes: str) -> list[str]:
    picked = [c for c in codes.split(",") if c][:8]
    unknown = [c for c in picked if not _known(c)]
    if unknown:
        raise HTTPException(400, f"unknown series: {', '.join(unknown[:5])}")
    return picked


@app.get("/api/health")
def health():
    """Healthy only if the real work succeeds: the catalogue loads and every series classifies (the step /api/meta
    needs). On 16 Dec 2026 a process running older code answered ok here while /api/meta failed on new series names;
    now that answers 500, so the supervisor restarts it. Classified once per data load, then cached."""
    d = data()
    if "classified" not in _state:
        taxonomy.table(list(d.catalogue.values()))
        _state["classified"] = True
    return {"ok": True, "series": len(d.codes), "code_version": CODE_VERSION, "started": STARTED}


@app.get("/api/ops")
def ops():
    """What the viewer needs to warn about stale data: the last refresh gate (quality/run_gate.py), the supervisor's
    heartbeat age, and the latest quality and coverage scores."""
    def read(name: str):
        p = DATA_DIR / "curated" / name
        try:
            return json.loads(p.read_text())
        except (OSError, ValueError):
            return None
    hb = DATA_DIR / "logs" / "supervisor.heartbeat"
    age = round(time.time() - hb.stat().st_mtime) if hb.exists() else None
    q, c = read("quality_score.json"), read("track_c_score.json")
    return {"gate": read("run_gate.json"), "supervisor_heartbeat_age_s": age,
            "quality": {k: q.get(k) for k in ("as_of", "quality", "quality_core")} if q else None,
            "coverage": {k: c.get(k) for k in ("as_of", "share", "share_cautious")} if c else None,
            "code_version": CODE_VERSION}


@app.get("/api/project")
def project():
    """The Project page: database size and scores, refreshes, the assistant's test results, the newsletter, the
    research reports and the open decisions, all read from files the system already writes."""
    from country_data.app.project import overview
    return JSONResponse(_clean(overview()))


@app.get("/api/candidates")
def candidates():
    """The Candidates page: the markets in config/candidates.toml by category, with the quantity and quality of each
    one's data, read from files the system already writes."""
    from country_data.app.candidates import candidates as shortlist
    return JSONResponse(_clean(shortlist()))


@app.get("/api/jumps/{iso3}")
def jumps(iso3: str):
    """The jumps behind a market's failed checks (country_data/quality/jumps.py), for the Candidates page."""
    from country_data.app.candidates import jump_list
    return JSONResponse(_clean(jump_list(iso3.upper())))


@app.post("/api/reload")
def reload():
    _state.clear()
    return {"ok": True, "series": len(data().codes)}


@app.get("/api/meta")
def meta():
    countries = [{"rank": i + 1, "iso3": c.iso3, "name": c.name, "relevance": c.relevance,
                  "time_to_data": c.time_to_data, "score": c.score, "access": c.access, "routes": list(c.routes)}
                 for i, c in enumerate(ranked(load_countries()))]
    refs = [{"iso3": c.iso3, "name": c.name} for c in load_countries() if c.reference]
    stages = [{"stage": k, "name": v[0], "layers": v[1]} for k, v in STAGES.items()]
    stages.append({"stage": 9, "name": "Company data", "layers": []})  # browsed in the Companies tab
    tax = taxonomy.table(list(data().catalogue.values()))
    series = [{**r, **tax.get(r["code"], {})} for r in data().meta.to_dict("records")]
    return JSONResponse(_clean({"series": series, "countries": countries, "references": refs, "stages": stages}))


@app.get("/api/obs")
def obs(codes: str = Query(...), inr: bool = False):
    out = {}
    for code in _codes(codes):
        s, unit = _values(code, inr)
        out[code] = {"unit": unit, "dates": [d.date().isoformat() for d in s.index],
                     "values": [round(float(v), 6) for v in s.to_numpy()]}
    return out


@app.get("/api/profile/{iso3}")
def profile(iso3: str):
    return JSONResponse(_clean(data().profile(iso3.upper()[:3])))


@app.get("/api/export.csv")
def export(codes: str = Query(...), inr: bool = False):
    cols = {c: _values(c, inr)[0] for c in _codes(codes)}
    buf = io.StringIO()
    pd.DataFrame(cols).rename_axis("date").to_csv(buf)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="series.csv"'})


FILTERS = ("iso3", "status", "exchange", "sector", "industry", "security_type", "listing_type", "size", "quality",
           "source", "compounder", "roe_check")


def _filters(**kw) -> dict[str, list[str]]:
    return {k: [x for x in v.split(",") if x] for k, v in kw.items() if v}


@app.get("/api/companies")
def company_list(iso3: str = "", exchange: str = "", sector: str = "", industry: str = "", security_type: str = "",
                 listing_type: str = "", size: str = "", quality: str = "", status: str = "", source: str = "",
                 compounder: str = "", roe_check: str = "", q: str = "", ranges: str = "", sort: str = "market_cap_usd",
                 desc: bool = True,
                 limit: int = Query(100, le=500), offset: int = 0):
    f = _filters(iso3=iso3, exchange=exchange, sector=sector, industry=industry, security_type=security_type,
                 listing_type=listing_type, size=size, quality=quality, status=status, source=source,
                 compounder=compounder, roe_check=roe_check)
    return JSONResponse(_clean(companies().page(f, q, sort, desc, limit, offset, parse_ranges(ranges))))


@app.get("/api/companies/facets")
def company_facets(iso3: str = "", exchange: str = "", sector: str = "", industry: str = "", security_type: str = "",
                   listing_type: str = "", size: str = "", quality: str = "", status: str = "", source: str = "",
                   compounder: str = "", roe_check: str = "", q: str = "", ranges: str = ""):
    f = _filters(iso3=iso3, exchange=exchange, sector=sector, industry=industry, security_type=security_type,
                 listing_type=listing_type, size=size, quality=quality, status=status, source=source,
                 compounder=compounder, roe_check=roe_check)
    return JSONResponse(_clean(companies().facets(f, q, parse_ranges(ranges))))


@app.get("/api/company/{symbol}/prices")
def company_prices(symbol: str, inr: bool = False):
    out = companies().prices(symbol, data() if inr else None)
    if out is None:
        raise HTTPException(404, f"no prices stored for {symbol}")
    return JSONResponse(_clean(out))


@app.get("/api/coverage")
def coverage():
    return JSONResponse(_clean(markets().coverage.to_dict("records")))


@app.get("/api/markets/heatmap")
def markets_heatmap(window: str = "1y", stat: str = "median", ccy: str = "inr"):
    return JSONResponse(_clean(markets().heatmap(window, stat, ccy)))


@app.get("/api/markets/index")
def markets_index(iso3: str, sector: str, stat: str = "median", ccy: str = "inr"):
    return JSONResponse(_clean(markets().index(iso3, sector, stat, ccy)))


# Completion per country (country_data.quality.completion): about 20 s to compute, so it runs in a background thread and the
# endpoint serves the latest snapshot; only the first request after start waits for it.
_completion: dict = {"data": None, "at": 0.0, "busy": False}
_completion_lock = __import__("threading").Lock()
COMPLETION_TTL = 120  # seconds


def _refresh_completion() -> None:
    from country_data.quality import completion
    try:
        data = completion.compute(DATA_DIR)
        with _completion_lock:
            _completion.update(data=data, at=__import__("time").time())
    finally:
        with _completion_lock:
            _completion["busy"] = False


@app.get("/api/completion")
def completion_status():
    import threading
    import time as _t
    with _completion_lock:
        first = _completion["data"] is None
        stale = _t.time() - _completion["at"] > COMPLETION_TTL
        start = stale and not _completion["busy"]
        if start:
            _completion["busy"] = True
    if start and first:
        _refresh_completion()
    elif start:
        threading.Thread(target=_refresh_completion, daemon=True).start()
    with _completion_lock:
        data = _completion["data"]
    if data is None:
        raise HTTPException(503, "completion is being computed; try again in a few seconds")
    return JSONResponse(_clean({**data, "refreshing": _completion["busy"]}))


@app.get("/api/verify")
def verify_summary():
    path = DATA_DIR / "curated" / "verify" / "summary.parquet"
    if not path.exists():
        return {"rows": [], "as_of": None}
    df = pd.read_parquet(path)
    return JSONResponse(_clean({"rows": df.drop(columns="as_of").to_dict("records"),
                                "as_of": str(df["as_of"].iat[0]) if len(df) else None}))


@app.get("/api/company/{symbol}/financials")
def company_financials(symbol: str, years: int = Query(10, le=18)):
    out = financials().annual(symbol, years=years)
    if out is None:
        raise HTTPException(404, f"no SEC filer with current ticker {symbol}")
    return JSONResponse(_clean(out))


# ---------------------------------------------------------------- chat (Claude over read-only tools; chat.py)

_chat: dict = {}


def _chat_parts():
    from country_data.app.chat import Sessions, Tools
    if "tools" not in _chat:
        _chat["tools"] = Tools(data, companies, markets, financials, DATA_DIR)
        _chat["sessions"] = Sessions()
    return _chat["tools"], _chat["sessions"]


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    context: dict | None = None
    focus: dict | None = None  # {kind: series|company|country|market_sector|scorecard|view, id, mode: isolation|context, label}


class ChatReset(BaseModel):
    session_id: str


@app.get("/api/chat/status")
def chat_status():
    """Claude or OpenAI when its API key is set; otherwise the local model if its server answers (scripts/models/dl/slm_serve.py)."""
    from country_data.app.chat import MODEL, provider
    who = provider()
    if who:
        from country_data.app.openai_chat import MODEL as OPENAI_MODEL
        return {"configured": True, "model": MODEL if who == "claude" else OPENAI_MODEL, "mode": who}
    from country_data.app.local_chat import local_status
    st = local_status()
    if st:
        return {"configured": True, "model": f"{st.get('model')} (local)", "mode": "local"}
    return {"configured": False, "model": MODEL, "mode": "none"}


@app.post("/api/chat")
def chat_stream(req: ChatRequest):
    import json
    from country_data.app.chat import chat
    if not req.message.strip():
        raise HTTPException(400, "empty message")
    tools, sessions = _chat_parts()

    def events():
        for ev in chat(sessions, tools, req.session_id, req.message, req.context, focus=req.focus):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/chat/reset")
def chat_reset(req: ChatReset):
    _chat_parts()[1].drop(req.session_id)
    return {"ok": True}


# ---------------------------------------------------------------- country scorecard (scorecard.py)

def _scorecard_dir() -> Path:
    return DATA_DIR / "curated" / "scorecard"


@app.get("/api/scorecard")
def scorecard(year: int | None = None):
    from country_data.research.scorecard import RULES, TITLES, UNITS
    d = _scorecard_dir()
    if not (d / "scorecard_long.parquet").exists():
        return {"years": [], "rules": [], "cells": [], "totals": []}
    long = pd.read_parquet(d / "scorecard_long.parquet")
    sc = pd.read_parquet(d / "scorecard.parquet")
    years = sorted(int(y) for y in sc["year"].unique())
    y = year if year in years else years[-1]
    cells = long[long["year"] == y][["iso3", "rule", "value", "score"]].to_dict("records")
    totals = sc[sc["year"] == y][["iso3", "total", "rules_scored", "as_of", "fwd_1y", "fwd_3y", "fwd_5y"]].copy()
    totals["as_of"] = totals["as_of"].astype(str)
    return JSONResponse(_clean({"year": y, "years": years, "as_of": str(totals["as_of"].iat[0]) if len(totals) else None,
                                "rules": [{"id": r, "title": TITLES[r], "unit": UNITS[r]} for r in RULES],
                                "cells": cells, "totals": totals.sort_values("total", ascending=False).to_dict("records")}))


@app.get("/api/scorecard/backtest")
def scorecard_backtest():
    p = _scorecard_dir() / "scorecard_backtest.parquet"
    return JSONResponse(_clean({"rows": pd.read_parquet(p).to_dict("records") if p.exists() else []}))


# ---------------------------------------------------------------- models and regimes (read-only views of saved runs)

def _ml_runs_dir() -> Path:
    return DATA_DIR / "curated" / "ml" / "runs"


def _json(p: Path) -> dict:
    import json
    return json.loads(p.read_text()) if p.exists() else {}


@app.get("/api/models/runs")
def model_runs(include_tests: bool = False):
    """Finished full model-ladder runs (all markets), newest first, with their validity status. Smoke tests on a
    few markets are left out unless `include_tests`."""
    runs = []
    for d in sorted(_ml_runs_dir().glob("*"), reverse=True):
        man = _json(d / "manifest.json")
        if not man or not (d / "metrics.json").exists() or (man.get("markets") != "all" and not include_tests):
            continue
        runs.append({"run_id": d.name, "test_years": man.get("test_years"), "models": man.get("models"),
                     "held_out": man.get("held_out"), "hours": round((man.get("total_seconds") or 0) / 3600, 1),
                     "status": _json(d / "status.json") or None})
    return JSONResponse(_clean({"runs": runs}))


@app.get("/api/models/run/{run_id}")
def model_run(run_id: str):
    """Per market and model: rank IC (primary metric) with Newey-West t and months; pooled rows; validity status.
    Metrics the status file marks invalid are not sent."""
    d = _ml_runs_dir() / run_id
    if not run_id.replace("-", "").isalnum() or not (d / "metrics.json").exists():
        raise HTTPException(404, "no such finished run")
    met, status = _json(d / "metrics.json"), _json(d / "status.json")
    bad_metrics = set(status.get("invalid_metrics", []))
    models = [m for m in met if m != "zero"]
    rows = []
    for m in models:
        for iso3, v in met[m]["markets"].items():
            ic = v.get("rank_ic", {})
            if ic.get("months"):
                rows.append({"model": m, "iso3": iso3, "ic": ic.get("mean"), "t": ic.get("t_nw"), "months": ic["months"]})
    pooled = {m: {k: v for k, v in met[m]["pooled"].items() if k not in bad_metrics} for m in models}
    # decile long-short by market, gross and net of trading costs (scripts/models/by_market_net.py), when computed
    bm = _json(d / "by_market.json")
    portfolios = [{"model": m, "iso3": iso3, **{k: v for k, v in s.items() if k not in bad_metrics}}
                  for m, per in bm.get("models", {}).items() if m not in status.get("invalid_models", [])
                  for iso3, s in per.items()]
    return JSONResponse(_clean({"run_id": run_id, "models": models, "rows": rows, "pooled": pooled,
                                "portfolios": portfolios, "portfolio_note": bm.get("robustness_not_preregistered"),
                                "manifest": _json(d / "manifest.json"), "status": status or None}))


@app.get("/api/dl")
def deep_learning():
    """Exploratory deep-learning tier and tool-call fine-tune (config/dl_prereg.toml): each piece's metrics once its
    step has finished, else null."""
    d = DATA_DIR / "curated" / "dl"
    slm = d / "slm" / "Qwen3-0.6B"
    return JSONResponse(_clean({
        "sequence": _json(d / "seq" / "metrics.json") or None,
        "graph": _json(d / "country" / "graph_metrics.json") or None,
        "allocation": _json(d / "country" / "alloc_metrics.json") or None,
        "physics": _json(d / "pinn" / "vasicek.json") or None,
        "language_model": {"eval": _json(slm / "eval.json") or None, "train": {k: v for k, v in (_json(slm / "train.json") or {}).items() if k != "losses"} or None},
    }))


@app.get("/api/regimes")
def regimes(months: int = Query(240, ge=12, le=1200)):
    """Per benchmark index: GARCH/GJR volatility, tail index, two-regime Markov parameters, and the filtered
    probability of the high-volatility regime (latest and the last `months` months)."""
    d = DATA_DIR / "curated" / "regimes"
    if not (d / "country_volatility.parquet").exists():
        return {"rows": [], "history": {}}
    v = pd.read_parquet(d / "country_volatility.parquet")
    p = pd.read_parquet(d / "country_regime_params.parquet")
    pr = pd.read_parquet(d / "country_regimes.parquet").sort_values(["iso3", "month"])
    latest = pr.groupby("iso3").tail(1).set_index("iso3")
    keep = ["iso3", "code", "first", "last", "hill_tail_index", "ann_vol", "garch_latest_vol_ann", "garch_longrun_vol_ann",
            "garch_half_life_days", "gjr_gamma"]
    rows = v[keep].merge(p.drop(columns=["code"]), on="iso3", how="left")
    rows["p_high_latest"] = rows["iso3"].map(latest["p_high_vol"])
    rows["p_month"] = rows["iso3"].map(latest["month"].astype(str).str[:7])
    for c in ("first", "last"):
        rows[c] = rows[c].astype(str)
    hist = {k: g["p_high_vol"].round(3).tolist()[-months:] for k, g in pr.groupby("iso3")}
    end = {k: str(g["month"].iat[-1])[:7] for k, g in pr.groupby("iso3")}
    return JSONResponse(_clean({"rows": rows.to_dict("records"), "history": hist, "history_end": end}))


@app.get("/api/issues")
def known_issues():
    """Known data issues and what was done about them (config/known_issues.toml)."""
    import tomllib
    p = paths.CONFIG / "known_issues.toml"
    return JSONResponse({"issues": tomllib.loads(p.read_text()).get("issue", []) if p.exists() else []})
