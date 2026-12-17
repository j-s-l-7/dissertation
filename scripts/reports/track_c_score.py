"""Track C (macro-investing database) scorecard: every CORE item of docs/DATASET_PLAN.md section 3, plus the classes
the plan lists as already stored, for the seven economies of the section 6 checklist (USA, euro area, GBR, JPN, CAN,
CHN, IND).

A cell is a list of groups; each group is a list of alternatives (series codes under data/curated/obs/*/<code>.parquet,
or paths under data/curated when they contain a '/'). A series counts as current when its last observation is within
the completion tab's lag allowance for its frequency (14 days for weekly sources). The cell is "stored" when every
group has a current alternative, "partial" when some group has any alternative (or only a fallback, or only stale
data), "missing" when none does. Skip cells have no free primary source (each names its known issue, and says whether
that was checked); n/a cells do not apply. Both are left out of the share; the cautious share counts the unchecked
skips as missing.

    ../venv/bin/python scripts/reports/track_c_score.py              # table, shares, stale list
    ../venv/bin/python scripts/reports/track_c_score.py --json       # also writes data/curated/track_c_score.json
    ../venv/bin/python scripts/reports/track_c_score.py --baseline   # the same rubric on the catalogue as committed (HEAD)
"""
from __future__ import annotations

import glob
import json
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / "data" / "curated"
ECON = ["USA", "EMU", "GBR", "JPN", "CAN", "CHN", "IND"]
NA = "n/a"
STALE_DAYS = {"D": 10, "M": 95, "Q": 280, "Y": 800}  # as country_data.quality.completion
WEEKLY = {"chicagofed", "cot"}


def skip(issue: str, probed: bool) -> dict:
    return {"skip": issue, "probed": probed}


def fallback(codes: list[str], issue: str, probed: bool) -> dict:
    return {"partial_if": codes, "skip": issue, "probed": probed}


def per(fn):
    return {e: fn(e) for e in ECON}


def same(cell):
    return {e: cell for e in ECON}


T4 = ("2Y", "5Y", "10Y", "30Y")
ITEMS = {
    # ---- classes the plan lists as already stored ----
    "Policy rate": per(lambda e: [[f"{e}.RATE.POLICY"]]),
    "10-year government yield": per(lambda e: [[f"{e}.YLD.10Y"]]),
    "FX and effective exchange rates": per(lambda e: ([[f"{e}.EER.NOMINAL_BROAD"]] if e == "USA"
                                                      else [[f"{e}.FXB.USD{c}" for c in ("CAD", "CNY", "EUR", "GBP", "INR", "JPY")],
                                                            [f"{e}.EER.NOMINAL_BROAD"]])),
    "Equity index": per(lambda e: [[f"{e}.IDX.{x}" for x in ("SPX", "SX5E", "UKX", "NKY", "TSX", "SHCOMP", "NIFTY")]]),
    "Commodities (global)": same([["WLD.CMD.BRENT"], ["WLD.CMDM.COPPER"]]),
    "Volatility indices (Cboe family, global)": same([["USA.VOL.VIX"], ["WLD.VOL.OVX"]]),
    "Prices and activity": per(lambda e: [[f"{e}.IMF.CPI", f"{e}.CPI.M_INDEX"],
                                          [f"{e}.IMF.GDP_REAL_SA", f"{e}.IMF.GDP_REAL_NSA", f"{e}.GDP.REAL_Q"]]),
    # ---- CORE gaps (section 3) ----
    "Overnight rate": {"USA": [["USA.RATE.SOFR", "USA.RATE.EFFR"]], "EMU": [["EMU.RATE.ESTR"]],
                       "GBR": [["GBR.RATE.SONIA"]], "JPN": [["JPN.RATE.TONA"]], "CAN": [["CAN.RATE.CORRA"]],
                       "CHN": fallback(["CHN.RATE.CALL"], "src-shibor-unreachable", True),
                       "IND": fallback(["IND.RATE.CALL"], "src-fbil-recaptcha", True)},
    "Government curve (2, 5, 10, 30 years)": {
        "USA": [[f"USA.YLD.{t}_D", f"USA.YLD.{t}_ZC"] for t in T4], "EMU": [[f"EMU.YLD.{t}_AAA"] for t in T4],
        "GBR": [[f"GBR.YLD.{t}_ZC"] for t in T4], "JPN": [[f"JPN.YLD.{t}_D"] for t in T4],
        "CAN": [[f"CAN.YLD.{t}_D"] for t in ("2Y", "5Y", "10Y", "LONG")],
        "CHN": [[f"CHN.YLD.{t}_CB"] for t in T4],
        "IND": fallback(["IND.YLD.10Y"], "src-fbil-recaptcha", True)},
    "Real yields and breakevens": {"USA": [["USA.REAL.10Y_ZC"], ["USA.BEI.10Y_ZC"]],
                                   "GBR": [["GBR.REAL.10Y_ZC"], ["GBR.BEI.10Y_ZC"]],
                                   "CAN": [["CAN.REAL.LONG_D"], ["CAN.BEI.LONG_D"]],
                                   "EMU": [["DEU.REAL.10Y", "EMU.REAL.10Y"], ["DEU.BEI.10Y", "EMU.BEI.10Y"]],
                                   "JPN": [["JPN.BEI.10Y"]],
                                   "CHN": NA,  # no inflation-linked government bonds (issue chn-ind-no-linker-curve)
                                   "IND": skip("chn-ind-no-linker-curve", False)},
    "Sovereign spread over US Treasuries": {**per(lambda e: [[f"{e}.SPR.10Y_UST"]]), "USA": NA},
    "FX carry (3-month rate differential)": {**per(lambda e: [[f"{e}.CARRY.3M_USD"]]), "USA": NA},
    "Equity breadth and valuations": per(lambda e: [[f"{e}.EQ.BREADTH_UP12M", f"{e}.EQ.BREADTH_HIGH52"],
                                                    [f"{e}.EQ.EARN_YIELD", f"{e}.VAL.CAPE"]]),
    # PBoC's bankers' survey and RBI's bank lending survey exist, as reports and press releases: missing, not skipped
    "Credit premium and lending survey": {"USA": [["USA.CRD.EBP"], ["USA.SLOOS.CI_STD_LARGE"]],
                                          "EMU": [["EMU.BLS.CREDIT_STD_NFC"]],
                                          "GBR": [["GBR.CCS.CREDIT_AVAIL"]], "JPN": [["JPN.SLOS.DI_LARGE"]],
                                          "CAN": [["CAN.SLOS.BUS_LEND"]], "CHN": [["CHN.PBOC.LOAN_DEMAND"]],
                                          "IND": [["IND.RBI.BLS_CREDIT"]]},
    "Bank flows, dollar liquidity, debt issuance": per(lambda e: [[f"{e}.BIS.LBS_CLAIMS"], [f"{e}.BIS.IDS_OUT"]]),
    # OECD has no euro-area CLI since 2023 (the European Commission's sentiment indicator stands in); India publishes
    # no retail sales index (issue ind-no-retail-index), so its cell has two groups
    "Leading, confidence and retail indicators": {
        **per(lambda e: [[f"{e}.OECD.CLI"], [f"{e}.OECD.BCI", f"{e}.OECD.CCI"], [f"{e}.OECD.RETAIL"]]),
        "EMU": [["EMU.OECD.CLI", "EMU.EC.ESI"], ["EMU.OECD.BCI", "EMU.OECD.CCI"], ["EMU.OECD.RETAIL"]],
        "CHN": [["CHN.OECD.CLI"], ["CHN.OECD.BCI", "CHN.OECD.CCI"], ["CHN.OECD.RETAIL", "CHN.NBS.RETAIL"]],
        "IND": [["IND.OECD.CLI"], ["IND.OECD.BCI", "IND.OECD.CCI"]]},
    "Financial conditions": {"USA": [["USA.FCI.NFCI"]], **{e: [[f"{e}.FCI.CISS"]] for e in ECON if e != "USA"},
                             "JPN": skip("src-fci-coverage", True), "CAN": skip("src-fci-coverage", True),
                             "IND": skip("src-fci-coverage", False)},
    "Positioning (CFTC)": {"USA": [["USA.COT.SPX_NET", "USA.COT.UST10Y_NET"]], "EMU": [["EMU.COT.EUR_NET"]],
                           "GBR": [["GBR.COT.GBP_NET"]], "JPN": [["JPN.COT.JPY_NET"]], "CAN": [["CAN.COT.CAD_NET"]],
                           "CHN": skip("src-cftc-no-cny-inr", True), "IND": skip("src-cftc-no-cny-inr", True)},
    "Balance of payments": per(lambda e: [[f"{e}.BOP.CA", f"{e}.IMF.BOP_CA"], [f"{e}.BOP.FA", f"{e}.IMF.BOP_FA"]]),
    "Point-in-time data vintages": {"USA": [["vintages/rtdsm_ROUTPUT.parquet"]],
                                    **{e: [[f"vintages/oecd_{e}.parquet"]] for e in ECON if e != "USA"}},
}


def _catalogue(texts: list[str]) -> dict[str, tuple[str, str]]:
    """code -> (freq, source) from the texts of series.toml and series_universe.toml. A layer's frequency is set in
    series.toml only; the generated file's rows inherit it (as country_data.core.catalogue.load_series merges them)."""
    layers = [tomllib.loads(t)["layers"] for t in texts]
    freq = {name: body.get("freq", "D") for name, body in layers[0].items()}
    out = {}
    for lay in layers:
        for name, body in lay.items():
            for row in body["rows"]:
                out[row[0]] = (body.get("freq", freq.get(name, "D")), row[2])
    return out


def load_catalogue(baseline: bool) -> dict[str, tuple[str, str]]:
    names = ["config/series.toml", "config/series_universe.toml"]
    if baseline:
        return _catalogue([subprocess.run(["git", "show", f"HEAD:{n}"], cwd=REPO, capture_output=True, text=True,
                                          check=True).stdout for n in names])
    return _catalogue([(REPO / n).read_text() for n in names])


class Scorer:
    def __init__(self, baseline: bool = False):
        self.baseline = baseline
        self.cat = load_catalogue(baseline)
        self.today = pd.Timestamp.today().normalize()
        self.stale: set[str] = set()

    def state(self, alt: str) -> str:
        """'current', 'stale' or 'absent'. The baseline counts only codes in the committed catalogue, and no tables."""
        if "/" in alt:
            return "absent" if self.baseline or not (ROOT / alt).exists() else "current"
        if alt not in self.cat:
            return "absent"
        files = glob.glob(str(ROOT / "obs" / "*" / f"{alt}.parquet"))
        if not files:
            return "absent"
        freq, source = self.cat[alt]
        dates = pd.read_parquet(files[0], columns=["date"])["date"]
        last = pd.Timestamp(dates.max()) if len(dates) else None
        limit = 14 if source in WEEKLY else STALE_DAYS.get(freq, 800)
        if last is None or (self.today - last).days > limit:
            self.stale.add(f"{alt} (last {last.date() if last is not None else 'none'})")
            return "stale"
        return "current"

    def cell(self, spec) -> str:
        if spec == NA:
            return NA
        if isinstance(spec, dict) and "partial_if" in spec:
            if any(self.state(a) != "absent" for a in spec["partial_if"]):
                return "partial"
            return "skip" if spec["probed"] else "skip?"
        if isinstance(spec, dict):
            return "skip" if spec["probed"] else "skip?"
        groups = [[self.state(a) for a in g] for g in spec]
        fresh = [any(s == "current" for s in g) for g in groups]
        some = [any(s != "absent" for s in g) for g in groups]
        return "stored" if all(fresh) else "partial" if any(some) else "missing"

    def score(self, items: dict | None = None) -> dict:
        rows, pts, den, unchecked = [], 0.0, 0, 0
        for item, cells in (items or ITEMS).items():
            states = {e: self.cell(cells[e]) for e in ECON}
            rows.append({"item": item, **states})
            for s in states.values():
                if s in ("stored", "partial", "missing"):
                    den += 1
                    pts += {"stored": 1.0, "partial": 0.5}.get(s, 0.0)
                elif s == "skip?":
                    unchecked += 1
        return {"as_of": datetime.now().isoformat(timespec="minutes"), "baseline": self.baseline,
                "share": pts / den if den else 0.0, "points": pts, "scored_cells": den,
                "share_cautious": pts / (den + unchecked) if den + unchecked else 0.0, "unchecked_skips": unchecked,
                "stale": sorted(self.stale), "rows": rows}


# Extended items (reports/Macro fund database scaling plan.md): what macro funds use beyond the checklist. Scored
# separately, so the 20-item share above stays comparable over time. A code that is not stored counts as missing.
EXTENDED = {
    "Central bank balance sheet": per(lambda e: [[f"{e}.CB.ASSETS"]]),
    "Nowcast (official)": {**per(lambda e: [[f"{e}.NOW.GDPNOW"]])},
    "Inflation expectations (survey)": per(lambda e: [[f"{e}.SPF.HICP_LT"]]),
    "Growth expectations (survey)": per(lambda e: [[f"{e}.SPF.RGDP_LT"]]),
    "Term premium (10 years)": per(lambda e: [[f"{e}.TP.10Y"]]),
    "OIS curve": {**per(lambda e: [[f"{e}.OIS.CURVE"]]), "GBR": [["GBR.RATE.3M_OIS"]]},
}


if __name__ == "__main__":
    scorer = Scorer(baseline="--baseline" in sys.argv)
    out = scorer.score()
    ext = scorer.score(EXTENDED)
    out["extended"] = {k: ext[k] for k in ("share", "points", "scored_cells", "rows")}
    mark = {"stored": "#", "partial": "~", "missing": ".", "skip": "s", "skip?": "s?", "n/a": "-"}
    print(f"{'item':46s} " + " ".join(f"{e:>3s}" for e in ECON))
    for r in out["rows"]:
        print(f"{r['item'][:46]:46s} " + " ".join(f"{mark[r[e]]:>3s}" for e in ECON))
    print("\n# stored (current)  ~ partial (or stale)  . missing  s skip, checked  s? skip, not checked  - n/a")
    print(f"Track C{' (baseline: catalogue at HEAD)' if out['baseline'] else ''}: {out['points']:.1f} of "
          f"{out['scored_cells']} scored cells = {100 * out['share']:.1f}%; counting the {out['unchecked_skips']} "
          f"unchecked skips as missing: {100 * out['share_cautious']:.1f}%")
    if out["stale"]:
        print("stale:", "; ".join(out["stale"]))
    print(f"\nExtended items (scored separately; what macro funds use beyond the checklist):")
    for r in ext["rows"]:
        print(f"{r['item'][:46]:46s} " + " ".join(f"{mark[r[e]]:>3s}" for e in ECON))
    print(f"Extended: {ext['points']:.1f} of {ext['scored_cells']} cells = {100 * ext['share']:.1f}%")
    if "--json" in sys.argv:
        p = ROOT / ("track_c_score_baseline.json" if out["baseline"] else "track_c_score.json")
        p.write_text(json.dumps(out, indent=1, default=str))
        print("written", p)
