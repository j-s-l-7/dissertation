"""The publishing gate: whether a series may be printed in Nishkarsh, and if not, why.

A series passes only if
  1. its source's licence allows commercial use and redistribution ("yes" or "attribution" in config/licences.toml;
     "inherits", "unverified", "permission" and "no" are refused, so derived series never pass on their own);
  2. its last value is within the freshness limit the database uses for its frequency (14 days for the weekly
     sources stored in daily layers), or within the row's own `max_age` in days when that is set;
  3. no open issue in config/known_issues.toml names the series code.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field

import pandas as pd

from country_data.core import paths
from country_data.core.licences import USABLE, load as load_licences
from country_data.quality.completion import STALE_DAYS, WEEKLY_SOURCES

ISSUES = paths.REPO / "config" / "known_issues.toml"


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""                                      # in English, for logs
    key: str = ""                                         # i18n key "held.<key>", for other languages
    slots: dict = field(default_factory=dict)


class Gate:
    def __init__(self, today, register: pd.DataFrame | None = None, issues: list[dict] | None = None):
        self.today = pd.Timestamp(today)
        reg = load_licences()[0] if register is None else register
        self.terms = {r.name: (r.commercial, r.redistribution, r.terms) for r in reg.itertuples()}
        if issues is None:
            with open(ISSUES, "rb") as f:
                issues = tomllib.load(f).get("issue", [])
        self.open = [(i["id"], " ".join(str(i.get(k, "")) for k in ("mechanism", "effect", "fix")))
                     for i in issues if i.get("status") == "open"]

    def check(self, spec, last, max_age: int | None = None) -> Verdict:
        commercial, redistribution, _ = self.terms.get(spec.source, ("missing", "missing", ""))
        if commercial not in USABLE or redistribution not in USABLE:
            return Verdict(False, f"licence: source {spec.source} is '{commercial}' for commercial use and "
                                  f"'{redistribution}' for redistribution", "licence",
                           {"source": spec.source, "commercial": commercial, "redistribution": redistribution})
        limit = max_age or (14 if spec.source in WEEKLY_SOURCES else STALE_DAYS.get(spec.freq, 800))
        last = pd.Timestamp(last)
        age = (self.today - last).days
        if age > limit:
            return Verdict(False, f"out of date: last value {last.day} {last:%b %Y}, {age} days old "
                                  f"(limit {limit} days)", "stale", {"date": last, "age": age, "limit": limit})
        named = re.compile(rf"(?<![A-Z0-9_.]){re.escape(spec.code)}(?![A-Z0-9_])")
        for issue_id, text in self.open:
            if named.search(text):
                return Verdict(False, f"open known issue {issue_id}", "issue", {"issue": issue_id})
        return Verdict(True)
