"""Exchanges' own index histories, keyless (probed 2026-12-09): a second source where Yahoo has the index, the only
local index where it does not. Raw replies are cached under data/raw/exchidx/, so a refresh asks only for recent data.

source_code formats:
  twse:TAIEX                  TWSE MI_5MINS_HIST: one month per request from 1999-01-05 (the endpoint rejects earlier
                              dates), daily close of the TAIEX (capitalisation-weighted, all listed shares). Months
                              before the previous one are cached for good; 4 s between requests (TWSE blocks faster
                              clients).
  tsetmc:32097828799138957    TSETMC CDN index history (Index/GetIndexB2History), daily close; TEDPIX from 2008-12-04.
                              Endpoint as documented by pytse-client (pytse_client/tse_settings.py).
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from .yahoo import NoData

HEADERS = {"User-Agent": "country-data-research-pipeline/0.1"}
RAW = Path(__file__).resolve().parents[2] / "data" / "raw" / "exchidx"
LICENCE = ("Exchange index data (TWSE, TSETMC): published free on the exchanges' websites; redistribution terms not "
           "verified, check before publishing")
TWSE_FIRST = (1999, 1)
TWSE_PAUSE = 4.0


def _get_json(url: str) -> dict:
    r = requests.get(url, headers=HEADERS, timeout=120)
    r.raise_for_status()
    return r.json()


def _num(x: str) -> float:
    return float(str(x).replace(",", ""))


def _twse(index: str) -> pd.Series:
    if index != "TAIEX":
        raise NoData(f"unknown TWSE index {index}")
    d = RAW / "twse_TAIEX"
    d.mkdir(parents=True, exist_ok=True)
    today = date.today()
    keep_from = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)  # refresh the last 2 months
    rows, y, m = [], *TWSE_FIRST
    while (y, m) <= (today.year, today.month):
        path = d / f"{y}{m:02d}.json"
        if path.exists() and (y, m) < keep_from:
            j = json.loads(path.read_text())
        else:
            j = _get_json(f"https://www.twse.com.tw/indicesReport/MI_5MINS_HIST?response=json&date={y}{m:02d}01")
            time.sleep(TWSE_PAUSE)
            if j.get("stat") != "OK" and (y, m) < keep_from:
                raise NoData(f"TWSE TAIEX {y}-{m:02d}: {j.get('stat')}")
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(j, ensure_ascii=False))
            tmp.replace(path)
        for r in j.get("data") or []:  # [ROC date 'YYY/MM/DD', open, high, low, close]
            yy, mm, dd = str(r[0]).strip().split("/")
            rows.append((pd.Timestamp(int(yy) + 1911, int(mm), int(dd)), _num(r[4])))
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    if not rows:
        raise NoData("no TAIEX rows")
    s = pd.Series(dict(rows)).sort_index()
    return s[s > 0]


def _tsetmc(code: str) -> pd.Series:
    d = RAW / "tsetmc_index"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{code}.json"
    j, err = None, None
    for attempt in range(3):  # the CDN answers 502 now and then
        try:
            j = _get_json(f"https://cdn.tsetmc.com/api/Index/GetIndexB2History/{code}")
            break
        except (requests.RequestException, ValueError) as e:
            err = e
            time.sleep(20 * (attempt + 1))
    if j is None:  # keep the last stored reply rather than fail the series
        if not path.exists():
            raise NoData(f"TSETMC index {code}: {err}")
        j = json.loads(path.read_text())
    else:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(j))
        tmp.replace(path)
    rows = j.get("indexB2") or []
    if not rows:
        raise NoData(f"TSETMC index {code}: no rows")
    s = pd.Series({pd.Timestamp(str(r["dEven"])): float(r["xNivInuClMresIbs"]) for r in rows}).sort_index()
    return s[s > 0]


def fetch_exchidx(source_code: str, kind: str = "") -> pd.Series:
    exchange, code = source_code.split(":", 1)
    if exchange == "twse":
        return _twse(code)
    if exchange == "tsetmc":
        return _tsetmc(code)
    raise NoData(f"unknown exchange index source {source_code}")
