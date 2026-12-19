"""Nishkarsh, the weekly newsletter: the figures and sentences of one edition.

config/newsletter.toml lists the sections, in order of importance, and the rows of series in each. `build` reads
each row's series, asks the publishing gate (gate.py) whether it may be printed, and works out the week's change
(the month's, for monthly data), how unusual that change is against the series' own weekly changes over three
years, the last time it moved as much, and whether its level is a record. The lead, "the week in one number", is the
candidate row with the most unusual move. Every number the edition prints is formatted here and recorded in
`Edition.figures`, so a test can check that the rendered issue prints nothing else. render.py lays it out.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.core import paths
from country_data.newsletter.gate import Gate, Verdict
from country_data.newsletter.i18n import EN, Lang

CONFIG = paths.REPO / "config" / "newsletter.toml"
WEEK = pd.Timedelta(days=7)
Z_WEEKS = 156          # the usual weekly change: standard deviation of the last three years of weekly changes
NOTABLE = 1.5          # below this many usual weekly changes, even the largest move makes a quiet week
SINCE_WEEKS = 520      # "its largest weekly rise since ..." looks back up to ten years
SINCE_MIN_WEEKS = 8    # ... and is said only when the last larger move is at least eight weeks old
WEEKLY = {"D", "W"}    # compared with the value a week earlier; slower data with the previous value
STYLES = {             # level format and default change unit for each row style
    "rate": ("{:.2f}", "bp"), "fx": ("{:,.2f}", "pct"), "index": ("{:,.1f}", "diff"),
    "gauge": ("{:.2f}", "diff"), "usd": ("{:,.2f}", "pct"), "contracts": ("{:,.0f}", "contracts"),
}
DIFF_FORMAT = {"index": "{:+.1f}", "gauge": "{:+.2f}"}
MINUS = "−"
NBSP = "\u00a0"


def _signed(text: str) -> str:
    return text.replace("-", MINUS)


def level_text(value: float, rc: dict, L: Lang = EN) -> str:
    """A level as printed: '4.84%', '₹91.99', '$63.20 a barrel', '−826k' (numbers in the language's digits)."""
    style = rc.get("style", "index")
    pattern = rc.get("format") or STYLES[style][0]
    number = L.n(_signed(pattern.format(value / 1000 if style == "contracts" else value)))
    if style == "contracts":
        number = L.t("level.k", n=number)
    suffix = rc.get("suffix", "%" if style == "rate" else "").replace(" ", NBSP, 1)
    return f"{rc.get('prefix', '')}{number}{suffix}"


def _pct_decimals(rc: dict) -> int:
    return rc.get("pct_decimals", 2 if rc.get("style") == "fx" else 1)


def change_of(new: float, old: float, kind: str) -> float:
    if kind == "bp":
        return (new - old) * 100
    if kind == "pct":
        return (new / old - 1) * 100
    return new - old                                   # diff, pp, contracts


def change_text(c: float, kind: str, rc: dict, L: Lang = EN) -> tuple[str, bool]:
    """('+18 bp', False), or ('unchanged', True) when the change rounds to zero as printed."""
    if kind == "bp":
        n, key = f"{c:+.0f}", "change.bp"
    elif kind == "pct":
        n, key = f"{c:+.{_pct_decimals(rc)}f}", "change.pct"
    elif kind == "pp":
        n, key = f"{c:+.2f}", "change.pp"
    elif kind == "contracts":
        n, key = f"{c / 1000:+,.0f}", "change.k"
    else:
        n, key = (rc.get("change_format") or DIFF_FORMAT.get(rc.get("style"), "{:+.2f}")).format(c), None
    if float(re.sub(r"[^0-9.]", "", n) or 0) == 0:
        return L.t("change.unchanged"), True
    n = L.n(_signed(n))
    return (L.t(key, n=n) if key else n), False


def size_text(c: float, kind: str, rc: dict, L: Lang = EN) -> str:
    """The size of a change for a sentence: '18 bp', '0.40%', '0.05 points', '12k contracts'."""
    a = abs(c)
    if kind == "bp":
        return L.t("size.bp", n=L.n(f"{a:.0f}"))
    if kind == "pct":
        return L.t("size.pct", n=L.n(f"{a:.{_pct_decimals(rc)}f}"))
    if kind == "pp":
        return L.t("size.pp", n=L.n(f"{a:.2f}"))
    if kind == "contracts":
        return L.t("size.contracts", n=L.n(f"{a / 1000:,.0f}"))
    pattern = (rc.get("change_format") or DIFF_FORMAT.get(rc.get("style"), "{:+.2f}")).replace("+", "")
    return L.t("size.points", n=L.n(pattern.format(a)))


@dataclass
class Row:
    key: str
    cfg: dict
    codes: tuple[str, ...]
    sources: tuple[str, ...]
    publishers: tuple[str, ...]
    history: pd.Series
    asof: pd.Timestamp
    weekly: bool
    kind: str
    value: float
    level: str
    change: float | None = None
    delta: str | None = None        # printed change, 'unchanged', or None when there is no earlier value
    unchanged: bool = False
    prior: pd.Timestamp | None = None
    z: float | None = None          # the change in usual weekly changes (weekly rows)
    usual: str = ""                 # |z| as printed, '2.4×'
    since: pd.Timestamp | None = None
    unmatched: bool = False         # no larger move in ten years of data
    record: str = ""
    low: str = ""                   # 52-week range
    high: str = ""

    @property
    def label(self) -> str:
        return self.cfg["label"]

    @property
    def section(self) -> str:
        return self.cfg["section"]

    @property
    def short(self) -> str:
        return self.cfg.get("short", self.cfg["label"])


@dataclass
class Edition:
    day: date                       # the Saturday it is dated
    number: int
    cfg: dict
    rows: dict[str, Row]
    held: list[tuple[str, Verdict]]     # (row label, why the gate held it back)
    lead: Row | None
    quiet: bool
    lead_text: str
    lead_chart: dict | None
    sections: list[dict]
    term: dict | None
    terms: dict[str, str]           # publisher -> licence terms, for the web edition's data note
    notes: dict
    figures: list[str] = field(default_factory=list)
    lang: Lang = field(default_factory=lambda: EN)     # the edition's language: its words and number formats

    @property
    def week_end(self) -> date:
        return self.day - timedelta(days=1)

    @property
    def publishers(self) -> list[str]:
        return list(dict.fromkeys(p for r in self.rows.values() for p in r.publishers))


def edition_day(today: date) -> date:
    """Editions are dated Saturday: today if it is one, else the coming Saturday."""
    return today + timedelta(days=(5 - today.weekday()) % 7)


def load_config(path: Path = CONFIG) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def build(data, day: date, cfg: dict | None = None, gate: Gate | None = None, notes: dict | None = None,
          lang: Lang | None = None) -> Edition:
    """One edition from `data` (an object with .catalogue {code: series spec} and .series(code)), in `lang`
    (English by default): the settings' words are replaced by the language's, figures are only formatted."""
    L = lang or EN
    cfg = L.apply(load_config() if cfg is None else cfg)
    gate = gate or Gate(day)
    figures: list[str] = []

    def fig(text: str) -> str:
        figures.append(text)
        return text

    rows, held = {}, []
    for rc in cfg.get("row", []):
        got = _read(data, rc, pd.Timestamp(day), gate)
        if isinstance(got, Verdict):
            held.append((rc["label"], got))
        else:
            row = _row(rc, got, cfg.get("publishers", {}), fig, L)
            rows[row.key] = row
    notes = notes or {}
    lead, quiet = _lead(rows)
    lead_text = notes.get("lead") or _lead_text(lead, quiet, fig, L)
    first = cfg.get("first_issue", day)
    number = max(1, (day - first).days // 7 + 1)
    sections = [s for s in (_section(sc, rows, cfg, lead, L) for sc in cfg.get("section", [])) if s]
    sources = dict.fromkeys(src for r in rows.values() for src in r.sources)
    names = cfg.get("publishers", {})
    terms: dict[str, list[str]] = {}
    for src in sources:
        t = gate.terms.get(src, ("", "", ""))[2]
        if t and t not in terms.setdefault(names.get(src, src), []):
            terms[names.get(src, src)].append(t)
    terms = {pub: "; ".join(ts) for pub, ts in terms.items()}
    return Edition(day, number, cfg, rows, held, lead, quiet, lead_text, _lead_chart(lead, L),
                   sections, _term(cfg.get("term", []), rows, number), terms, notes, figures, L)


def _read(data, rc: dict, cutoff: pd.Timestamp, gate: Gate):
    """[(spec, series)] for the row's code (and divisor), or the Verdict that holds the row back."""
    out = []
    for code in [rc["code"]] + ([rc["divide"]] if rc.get("divide") else []):
        spec = data.catalogue.get(code)
        if spec is None:
            return Verdict(False, f"{code} is not in the catalogue", "catalogue", {"code": code})
        try:
            s = data.series(code)
        except Exception as e:                       # unreadable data holds the row back; it does not stop the issue
            return Verdict(False, f"could not read {code}: {e}", "unreadable", {"code": code, "error": str(e)})
        s = pd.Series(s, dtype=float).dropna()
        s.index = pd.DatetimeIndex(s.index).as_unit("ns")
        s = s[~s.index.duplicated(keep="last")].sort_index()
        s = s[s.index <= cutoff]
        if s.empty:
            return Verdict(False, f"no data for {code}", "nodata", {"code": code})
        verdict = gate.check(spec, s.index[-1], rc.get("max_age"))
        if not verdict.ok:
            return verdict
        out.append((spec, s))
    return out


def _row(rc: dict, got: list, names: dict, fig, L: Lang = EN) -> Row:
    (spec, s), *other = got
    if other:                                        # a cross rate: this series over another, on common dates
        both = pd.concat([s, other[0][1]], axis=1, join="inner")
        s = both.iloc[:, 0] / both.iloc[:, 1] * rc.get("scale", 1)
    kind = rc.get("change") or STYLES[rc.get("style", "index")][1]
    asof, value = s.index[-1], float(s.iloc[-1])
    sources = tuple(dict.fromkeys(sp.source for sp, _ in got))
    row = Row(key=rc.get("key", rc["code"]), cfg=rc, codes=tuple(sp.code for sp, _ in got), sources=sources,
              publishers=tuple(dict.fromkeys(names.get(src, src) for src in sources)), history=s, asof=asof,
              weekly=spec.freq in WEEKLY, kind=kind, value=value, level=fig(level_text(value, rc, L)))
    prior = s[s.index <= asof - WEEK] if row.weekly else s.iloc[:-1]
    if len(prior):
        row.prior, row.change = prior.index[-1], change_of(value, float(prior.iloc[-1]), kind)
        text, row.unchanged = change_text(row.change, kind, rc, L)
        row.delta = fig(text)
        if row.weekly and not row.unchanged:
            _surprise(row, s, fig, L)
    year = s[s.index > asof - pd.Timedelta(days=365)]
    row.low, row.high = fig(level_text(float(year.min()), rc, L)), fig(level_text(float(year.max()), rc, L))
    earlier = s.iloc[:-1]
    if len(earlier):
        if rc.get("record_high") and value > earlier.max():
            row.record = rc["record_high"].format(start=fig(L.n(str(s.index[0].year))))
        elif rc.get("record_low") and value < earlier.min():
            row.record = rc["record_low"].format(start=fig(L.n(str(s.index[0].year))))
    return row


def _surprise(row: Row, s: pd.Series, fig, L: Lang = EN) -> None:
    """How unusual the week's change is, and when the series last moved as much in the same direction."""
    anchors = pd.DatetimeIndex([row.asof - WEEK * k for k in range(SINCE_WEEKS + 2)])
    vals = s.asof(anchors).to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        moves = pd.Series([change_of(vals[k], vals[k + 1], row.kind) for k in range(SINCE_WEEKS + 1)],
                          index=anchors[:-1]).replace([np.inf, -np.inf], np.nan)
    past = moves.iloc[1:]
    usual = past.iloc[:Z_WEEKS].dropna()
    if len(usual) >= 26 and usual.std() > 0:
        row.z = row.change / usual.std()
        row.usual = fig(L.t("change.usual", n=L.n(f"{abs(row.z):.1f}")))
    larger = past[(np.sign(past) == np.sign(row.change)) & (past.abs() >= abs(row.change))]
    if len(larger):
        row.since = larger.index[0]
    else:
        row.unmatched = int(past.notna().sum()) >= SINCE_WEEKS


def _lead(rows: dict[str, Row]) -> tuple[Row | None, bool]:
    """The candidate whose weekly change is largest against its usual weekly change; quiet if even that is small."""
    cands = [r for r in rows.values() if r.cfg.get("lead") and r.z is not None
             and abs(r.change) >= r.cfg.get("min_move", 0)]
    if not cands:
        return None, True
    best = max(cands, key=lambda r: abs(r.z))
    return best, abs(best.z) < NOTABLE


def _lead_text(r: Row | None, quiet: bool, fig, L: Lang = EN) -> str:
    """The lead sentence: one whole sentence per case, so a translation can follow its own word order."""
    if r is None:
        return L.t("lead.none")
    rc, up = r.cfg, r.change > 0
    slots = {"say": rc.get("say", r.label), "verb": rc.get("up" if up else "down", L.t("verb.up" if up else "verb.down")),
             "size": fig(size_text(r.change, r.kind, rc, L)), "after": f" {rc['after']}" if rc.get("after") else "",
             "date": L.dm(r.asof), "level": r.level}
    noun = rc.get("up_noun" if up else "down_noun", L.t("noun.up" if up else "noun.down"))
    if r.record:
        text = L.t("lead.record", record=r.record, **slots)
    elif r.since is not None and r.asof - r.since >= SINCE_MIN_WEEKS * WEEK:
        text = L.t("lead.since", noun=noun, since=L.dmy(r.since), **slots)
    elif r.since is None and r.unmatched:
        text = L.t("lead.decade", noun=noun, **slots)
    else:
        text = L.t("lead.plain", **slots)
    return text + (L.t("lead.quiet") if quiet else "")


def _section(sc: dict, rows: dict[str, Row], cfg: dict, lead: Row | None, L: Lang = EN) -> dict | None:
    mine = [r for r in rows.values() if r.section == sc["id"]]
    if not mine:
        return None
    groups: dict[str, list[Row]] = {}
    for r in mine:
        groups.setdefault(r.cfg.get("bullet", r.key), []).append(r)
    bullets = [_bullet(g, L) for g in groups.values()]
    email = [_bullet(kept, L) for g in groups.values() if (kept := [r for r in g if r.cfg.get("email", True)])]
    charts = []
    for c in cfg.get("chart", []):
        chart = _chart(c, rows) if c["section"] == sc["id"] else None
        if chart and not (len(chart["lines"]) == 1 and chart["lines"][0]["row"] is lead):
            charts.append(chart)                     # the lead's own series is already drawn at the top
    return {**sc, "rows": mine, "bullets": bullets, "email_bullets": email, "charts": charts}


def _bullet(rows: list[Row], L: Lang = EN) -> tuple[str, str]:
    """One line for the rows that share a bullet, and its credit: publishers, and the date for weekly data."""
    head = rows[0].cfg.get("head")
    still = len(rows) > 1 and all(r.unchanged for r in rows)
    months = {(r.asof.year, r.asof.month) for r in rows}
    one_month = len(rows) > 1 and not any(r.weekly for r in rows) and len(months) == 1
    parts = []
    for i, r in enumerate(rows):
        name = r.short if head or i else r.label
        item = (L.t("bullet.item_month", name=name, level=r.level, month=L.month(r.asof))
                if not r.weekly and not one_month else L.t("bullet.item", name=name, level=r.level))
        bits = []
        if r.delta is not None and not still:
            if r.unchanged:
                bits.append(L.t("bullet.unchanged") if r.weekly else
                            L.t("bullet.unchanged_from", month=L.month(r.prior)))
            else:
                note = r.cfg.get("up_note" if r.change > 0 else "down_note", "")
                on = {} if r.weekly else {"month": L.month(r.prior)}
                key = "bullet.change" + ("" if r.weekly else "_on") + ("_note" if note else "")
                bits.append(L.t(key, delta=r.delta, note=note, **on))
        if r.cfg.get("note"):
            bits.append(r.cfg["note"])
        parts.append(L.t("bullet.bits", item=item, bits=L.t("bullet.bits_sep").join(bits)) if bits else item)
    items = L.t("bullet.sep").join(parts)
    when = L.month(rows[0].asof) if one_month else ""
    if head:
        key = "bullet.head" + ("_month" if when else "") + ("_still" if still else "")
        text = L.t(key, head=head, month=when, items=items)
    elif when:
        text = L.t("bullet.month", month=when, items=items)
    elif still:
        text = L.t("bullet.still", items=items)
    else:
        text = items
    credit = L.t("credit.sep").join(dict.fromkeys(p for r in rows for p in r.publishers))
    if any(r.cfg.get("divide") for r in rows):
        credit = L.t("credit.crosses", pubs=credit)
    if all(r.weekly for r in rows):
        first, last = min(r.asof for r in rows), max(r.asof for r in rows)
        if first == last:
            span = L.dm_short(last)
        elif first.month == last.month:
            span = L.t("span.days", day1=L.n(str(first.day)), day2=L.n(str(last.day)), mon=L.mon(last))
        else:
            span = L.t("span.months", day1=L.n(str(first.day)), mon1=L.mon(first), day2=L.n(str(last.day)),
                       mon2=L.mon(last))
        credit = L.t("credit.dated", credit=credit, span=span)
    return text, credit


def _chart(c: dict, rows: dict[str, Row]) -> dict | None:
    """A chart's lines, drawn only from rows that passed the gate: a held-back series is never plotted."""
    names = c.get("names") or []
    found = [(names[i] if i < len(names) else None, rows[k]) for i, k in enumerate(c["codes"]) if k in rows]
    if not found:
        return None
    end = max(r.asof for _, r in found)
    start = end - pd.DateOffset(months=c.get("months", 24))
    lines = [{"name": n if len(found) > 1 else None, "row": r, "series": r.history[r.history.index >= start]}
             for n, r in found]
    return {**c, "lines": lines}


def _lead_chart(r: Row | None, L: Lang = EN) -> dict | None:
    if r is None:
        return None
    return _chart({"section": "lead", "title": r.label, "subtitle": L.t("chart.lead_subtitle"), "codes": [r.key],
                   "months": 24, "email": True}, {r.key: r})


def _term(terms: list[dict], rows: dict[str, Row], number: int) -> dict | None:
    """The term of the week: the entries take turns, skipping any whose figure is held back."""
    for k in range(len(terms)):
        t = terms[(number - 1 + k) % len(terms)]
        if t["code"] in rows:
            return {**t, "row": rows[t["code"]]}
    return None
