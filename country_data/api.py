"""Viewer API (FastAPI, same shape as the Rebirth Assistant backend: routes under /api, CORS for the
Next.js frontend). Local only: `python -m country_data serve` binds 127.0.0.1.

  GET  /api/health
  GET  /api/meta                          series metadata, ranked countries, stages
  GET  /api/obs?codes=A,B&inr=true        observations, optionally converted to INR (max 8 series)
  GET  /api/profile/{iso3}                latest value of every series of a country + text layers
  GET  /api/export.csv?codes=A,B&inr=true wide CSV of the selected series
  POST /api/reload                        re-read the store after a scraper run
  GET  /api/companies?iso3=&sector=...     company list with filters, sorted, paged
  GET  /api/companies/facets?iso3=...      counts per filter value under the other active filters
  GET  /api/company/{symbol}/prices?inr=   daily close, adjusted close and volume of one company
"""
from __future__ import annotations

import io
import os
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from . import taxonomy
from .catalogue import STAGES, load_countries, ranked
from .companies import Companies
from .viewdata import Data, _clean

DATA_DIR = Path(os.environ.get("COUNTRY_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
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


def _codes(codes: str) -> list[str]:
    picked = [c for c in codes.split(",") if c][:8]
    unknown = [c for c in picked if c not in data().codes]
    if unknown:
        raise HTTPException(400, f"unknown series: {', '.join(unknown[:5])}")
    return picked


@app.get("/api/health")
def health():
    return {"ok": True, "series": len(data().codes)}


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
        s, unit = data().values(code, inr)
        out[code] = {"unit": unit, "dates": [d.date().isoformat() for d in s.index],
                     "values": [round(float(v), 6) for v in s.to_numpy()]}
    return out


@app.get("/api/profile/{iso3}")
def profile(iso3: str):
    return JSONResponse(_clean(data().profile(iso3.upper()[:3])))


@app.get("/api/export.csv")
def export(codes: str = Query(...), inr: bool = False):
    cols = {c: data().values(c, inr)[0] for c in _codes(codes)}
    buf = io.StringIO()
    pd.DataFrame(cols).rename_axis("date").to_csv(buf)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="series.csv"'})


FILTERS = ("iso3", "exchange", "sector", "industry", "security_type", "listing_type", "size")


def _filters(**kw) -> dict[str, list[str]]:
    return {k: [x for x in v.split(",") if x] for k, v in kw.items() if v}


@app.get("/api/companies")
def company_list(iso3: str = "", exchange: str = "", sector: str = "", industry: str = "", security_type: str = "",
                 listing_type: str = "", size: str = "", q: str = "", sort: str = "market_cap_usd",
                 desc: bool = True, limit: int = Query(100, le=500), offset: int = 0):
    f = _filters(iso3=iso3, exchange=exchange, sector=sector, industry=industry, security_type=security_type,
                 listing_type=listing_type, size=size)
    return JSONResponse(_clean(companies().page(f, q, sort, desc, limit, offset)))


@app.get("/api/companies/facets")
def company_facets(iso3: str = "", exchange: str = "", sector: str = "", industry: str = "", security_type: str = "",
                   listing_type: str = "", size: str = "", q: str = ""):
    f = _filters(iso3=iso3, exchange=exchange, sector=sector, industry=industry, security_type=security_type,
                 listing_type=listing_type, size=size)
    return JSONResponse(_clean(companies().facets(f, q)))


@app.get("/api/company/{symbol}/prices")
def company_prices(symbol: str, inr: bool = False):
    out = companies().prices(symbol, data() if inr else None)
    if out is None:
        raise HTTPException(404, f"no prices stored for {symbol}")
    return JSONResponse(_clean(out))
