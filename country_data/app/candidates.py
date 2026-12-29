"""The owner's shortlist of markets, with the quantity and quality of each one's data, for the viewer's Candidates page
(GET /api/candidates). The list and its categories (developed, emerging, frontier, standalone) are kept by hand in
config/candidates.toml; every figure is read from files the system already writes, nothing is fetched.

Per market: country series (how many, how many on time, how many daily or monthly, first year), company prices (price
files, home listings, first and newest date, delisted companies kept), company reports, and the World Bank
political-stability score (shown as a warning only). Quality, each measure meaning one thing:
  suspect       share of companies with a price jump that is still an unproven or unclear error (jumps judged real, a few
                price ticks, a trade in a rarely traded share, or proven wrong and corrected do not count), a month above
                10x, or no recent price
  thin          share of companies that did not trade on more than half of the last three years' days: true, not an error
  check_failed  share failing verify's price checks, after corrections
  issues        open problems in the data itself; `blocked` lists sources that refuse scripts or need a key, and
                `handled` the problems already screened or documented
`jump_list` gives one market's jumps with the verdict, the evidence and, for real ones, the likely reason.
"""
from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path

import pandas as pd

from country_data.core import paths

ZERO_VOL_SHARE = 0.5  # as in the equity build (summaries.ZERO_VOL_SHARE)
CATEGORIES = [("developed", "Developed"), ("emerging", "Emerging"), ("frontier", "Frontier"), ("standalone", "Standalone")]
# a series is on time when its newest value is no older than this many days for its frequency (as in the README)
STALE_DAYS = {"D": 10, "M": 95, "Q": 280, "Y": 800}
# company reports from sources other than the two linked to shares at home (LINKED_REPORTS)
OTHER_REPORTS = {"USA": "SEC filings: 17.8M reported figures, earnings releases, insider trades, fund holdings",
                 "TWN": "Quarterly XBRL reports: 54.4M reported figures",
                 "IND": "Annual reports, call transcripts and presentations, reported figures (the Scraper)"}

# annual reports matched to a share by name: what the page calls them, and the table under equity/exchange
LINKED_REPORTS = {"European annual reports": "EUR/esef_entities.parquet",
                  "annual reports at the US SEC": "USA/sec_home_links.parquet"}


def _read(p: Path, columns: list[str] | None = None) -> pd.DataFrame:
    try:
        return pd.read_parquet(p, columns=columns)
    except (OSError, ValueError, KeyError):
        return pd.DataFrame(columns=columns or [])


def _num(x):
    return None if x is None or pd.isna(x) else float(x)


def _names(cfg: Path) -> dict[str, str]:
    out: dict[str, str] = {"TWN": "Taiwan"}
    for f, key in ((cfg / "economies.toml", "economy"), (cfg / "countries.toml", "country")):
        try:
            for e in tomllib.loads(f.read_text())[key]:
                out.setdefault(e["iso3"], e["name"].replace(" (reference)", ""))
        except (OSError, KeyError, tomllib.TOMLDecodeError):
            pass
    return out


def _regions(cfg: Path) -> dict[str, str]:
    try:
        return {e["iso3"]: e.get("region", "") for e in tomllib.loads((cfg / "economies.toml").read_text())["economy"]}
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return {}


def _price_files(d: Path) -> int:
    try:
        return sum(1 for e in os.scandir(d) if e.name.endswith(".parquet"))
    except OSError:
        return 0


def _stability(cur: Path, iso3: str) -> tuple[float | None, int | None]:
    o = _read(cur / "obs" / "political" / f"{iso3}.POL.WGI_PV.parquet")
    if o.empty or "value" not in o:
        return None, None
    o = o.dropna(subset=["value"]).sort_values("date")
    return (round(float(o["value"].iloc[-1]), 2), int(pd.Timestamp(o["date"].iloc[-1]).year)) if len(o) else (None, None)


def _issues(iso3: str, issues: list[dict]) -> dict[str, list[str]]:
    """The market's entries in config/known_issues.toml: open data problems, blocked sources, and handled ones."""
    mine = [i for i in issues if re.search(rf"\b{iso3}\b", str(i.get("market", ""))) and i.get("status") != "fixed"]
    blocked = [i["id"] for i in mine if i["id"].startswith("src-")]
    return {"open_issues": [i["id"] for i in mine if i["id"] not in blocked and i.get("status") == "open"], "blocked": blocked,
            "handled": [i["id"] for i in mine if i["id"] not in blocked and i.get("status") != "open"]}


def market(iso3: str, cur: Path, series: pd.DataFrame, stats: pd.DataFrame, cover: pd.DataFrame, classes: pd.DataFrame,
           linked: dict[str, pd.Series], issues: list[dict], today: pd.Timestamp, jumps: pd.DataFrame) -> dict:
    """The data quantity and quality of one market. `linked`: companies per market with each kind of report."""
    s = series[series["country_iso3"] == iso3]
    if len(s):
        age = (today - pd.to_datetime(s["last_date"])).dt.days
        on_time = (age <= s["freq"].map(STALE_DAYS).fillna(800)).mean()
    else:
        on_time = None
    st = stats[stats["iso3"] == iso3]
    cl = classes[classes["iso3"] == iso3]
    ver = _read(cur / "verify" / f"prices_{iso3}.parquet", ["failed"])
    cv = cover[cover["iso3"] == iso3]
    pv, pv_year = _stability(cur, iso3)
    jm = jumps[jumps["iso3"] == iso3]
    doubt = set(jm.loc[jm["verdict"].eq("unclear") | (jm["verdict"].eq("error") & ~jm["proven"].astype(bool)), "symbol"])
    suspect = st["symbol"].isin(doubt) | (st["extreme_months"] > 0) | st["stale"].astype(bool)
    reports = []
    if iso3 in OTHER_REPORTS:
        reports.append(OTHER_REPORTS[iso3])
    reports += [f"{int(n[iso3]):,} {'company' if n[iso3] == 1 else 'companies'} with {kind}"
                for kind, n in linked.items() if n.get(iso3)]
    return {
        "series": int(len(s)),
        "series_on_time": _num(on_time),
        "series_high_freq": int(s["freq"].isin(["D", "M"]).sum()),
        "values": int(s["n_obs"].sum()) if len(s) else 0,
        "first_year": int(str(s["first_date"].min())[:4]) if len(s) else None,
        "companies": _price_files(cur / "equity" / "prices" / iso3),
        "home_listed": int((cl["listing_type"] == "primary").sum()) if len(cl) else None,
        "prices_from": str(st["first_date"].min())[:10] if len(st) else None,
        "newest_price": str(pd.to_datetime(st["last_date"]).max().date()) if len(st) else None,
        "suspect": _num(suspect.mean()) if len(st) else None,
        # a source without volumes (the Philippine exchange's charts) says nothing about trading
        "thin": _num((st["zero_volume_share"] > ZERO_VOL_SHARE).mean()) if (st["zero_volume_share"] < 1).mean() > 0.05 else None,
        "jumps": {k: int(v) for k, v in jm["verdict"].value_counts().items()},
        "corrected": int(jm["proven"].astype(bool).sum()),
        "check_failed": _num(ver["failed"].astype(bool).mean()) if len(ver) else None,
        "delisted": int(cv["delisted_with_prices"].iloc[0]) if len(cv) and pd.notna(cv["delisted_with_prices"].iloc[0]) else None,
        "reports": reports,
        **_issues(iso3, issues),
        "stability": pv,
        "stability_year": pv_year,
    }


def candidates(data: Path = paths.DATA, cfg: Path = paths.CONFIG) -> dict:
    try:
        plan = tomllib.loads((cfg / "candidates.toml").read_text())
    except (OSError, tomllib.TOMLDecodeError):
        plan = {}
    cur = data / "curated"
    eq = cur / "equity"
    series = _read(cur / "series.parquet", ["country_iso3", "freq", "n_obs", "first_date", "last_date"])
    stats = _read(eq / "company_stats.parquet", ["symbol", "iso3", "first_date", "last_date", "extreme_months", "stale",
                                                 "zero_volume_share"])
    jumps = _read(cur / "verify" / "jumps.parquet", ["iso3", "symbol", "verdict", "proven"])
    cover = _read(eq / "coverage.parquet", ["iso3", "delisted_with_prices"])
    classes = _read(eq / "classification.parquet", ["iso3", "listing_type"])
    # the market of the linked share, not the company's home: Airbus counts for France
    home = pd.concat([_read(eq / f"{t}.parquet", ["symbol", "iso3"]) for t in ("company", "india_companies", "eod_companies")])
    home = home.drop_duplicates("symbol").set_index("symbol")["iso3"]
    linked = {kind: _read(eq / "exchange" / f, ["symbol"])["symbol"].dropna().drop_duplicates().map(home).value_counts()
              for kind, f in LINKED_REPORTS.items()}
    try:
        issues = tomllib.loads((cfg / "known_issues.toml").read_text()).get("issue", [])
    except (OSError, tomllib.TOMLDecodeError):
        issues = []
    today = pd.Timestamp.today().normalize()
    names, regions, notes = _names(cfg), _regions(cfg), plan.get("notes", {})
    rows = []
    for key, label in CATEGORIES:
        for iso3 in plan.get(key, []):
            rows.append({"iso3": iso3, "name": names.get(iso3, iso3), "category": label, "region": regions.get(iso3, "Asia" if iso3 == "TWN" else ""),
                         "note": notes.get(iso3), **market(iso3, cur, series, stats, cover, classes, linked, issues, today, jumps)})
    excluded = [{"iso3": x["iso3"], "name": names.get(x["iso3"], x["iso3"]), "reason": x.get("reason", "")}
                for x in plan.get("excluded", [])]
    return {"as_of": plan.get("as_of"), "categories": [label for _, label in CATEGORIES], "markets": rows,
            "excluded": excluded}


JUMP_COLUMNS = ["symbol", "date", "kind", "ratio", "size", "verdict", "proven", "why", "reason", "reason_kind", "reason_link"]


def jump_list(iso3: str, data: Path = paths.DATA, limit: int = 400) -> dict:
    """One market's price jumps for the page: real ones with their likely reason first (explained ones on top, newest
    first), then errors, then unclear ones; moves of a few ticks and trades in untraded shares are only counted."""
    j = _read(data / "curated" / "verify" / "jumps.parquet")
    j = j[j["iso3"] == iso3] if len(j) else j
    if j.empty:
        return {"iso3": iso3, "counts": {}, "corrected": 0, "jumps": []}
    names = _read(data / "curated" / "equity" / "company.parquet", ["symbol", "name"]).drop_duplicates("symbol")
    counts = {k: int(v) for k, v in j["verdict"].value_counts().items()}
    t = j[~j["verdict"].isin(["tick", "thin"])].reindex(columns=JUMP_COLUMNS).merge(names, on="symbol", how="left")
    t["_o"] = t["verdict"].map({"real": 0, "error": 2, "unclear": 3}) + (t["verdict"].eq("real") & t["reason_kind"].eq("not found"))
    t = t.sort_values(["_o", "date"], ascending=[True, False])
    part = pd.concat([g.head(limit // 4) for _, g in t.groupby("_o")]).drop(columns="_o")
    return {"iso3": iso3, "counts": counts, "corrected": int(j["proven"].astype(bool).sum()),
            "explained": int((j["verdict"].eq("real") & j["reason_kind"].ne("not found")).sum()) if "reason_kind" in j else 0,
            "jumps": part.astype(object).where(part.notna(), None).to_dict("records")}


if __name__ == "__main__":
    print(json.dumps(candidates(), indent=1, default=str)[:3000])
