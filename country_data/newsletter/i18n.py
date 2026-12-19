"""Languages for Nishkarsh. English is the source. Its words are config/newsletter.toml (rows, sections, charts,
terms, footer) and the phrases in TEXT below, which the code fills with figures and dates. Another language is an
overlay file, config/newsletter.<code>.toml, with the same keys in that language:

    [meta]                digits = "latin" or "native"; grouping = "western" or "indian"; script = "devanagari";
                          latin_ok = words allowed in Latin script (tickers, names)
    [text]                every key of TEXT: whole sentences and clauses with named slots ({level}, {date}), so a
                          translator follows the language's own word order and agreement
    [months]              full = 12 names, short = 12 abbreviations
    [top]                 dek, method, disclaimer, name_note
    [row."<row key>"]     label, short, say, after, up, down, up_noun, down_noun, up_note, down_note, note, head,
                          record_high, record_low, suffix
    [section.<id>]        title, more, blurb
    [chart."<id>-<n>"]    title, subtitle, names (the section's n-th chart)
    [term."<code>"]       term, text

Figures are never translated: code formats them (digits and grouping per language) and fills the slots, so every
language edition prints the same numbers as the English one, which checks.py verifies. Keys missing from an overlay
are recorded in Lang.missing and stop that language's send.
"""
from __future__ import annotations

import copy
import re
import tomllib
from dataclasses import dataclass, field
from html import escape as E

from country_data.core import paths

CONFIG_DIR = paths.REPO / "config"

# English phrases, exactly as printed. Keys ending in HTML text are used by render.py inside HTML (entities allowed);
# the slots there are escaped, the phrase itself is not.
TEXT = {
    # the lead sentence (edition.py), one whole sentence per case
    "verb.up": "rose", "verb.down": "fell", "noun.up": "rise", "noun.down": "fall",
    "lead.plain": "{say} {verb} {size}{after} in the week to {date}, to {level}.",
    "lead.record": "{say} {verb} {size}{after} in the week to {date}, to {level}, {record}.",
    "lead.since": "{say} {verb} {size}{after} in the week to {date}, to {level}, its largest weekly {noun} since the "
                  "week to {since}.",
    "lead.decade": "{say} {verb} {size}{after} in the week to {date}, to {level}, its largest weekly {noun} in at "
                   "least ten years.",
    "lead.quiet": " Otherwise a quiet week: no headline rate, nor the rupee, moved much more than it usually does.",
    "lead.none": "A quiet week: none of the headline rates, nor the rupee, moved by a printable amount.",
    "lead.week_to": "week to {date}",
    # figures: changes, sizes in sentences, thousands
    "change.bp": "{n} bp", "change.pct": "{n}%", "change.pp": "{n} pp", "change.k": "{n}k",
    "change.unchanged": "unchanged", "change.usual": "{n}×",
    "size.bp": "{n} bp", "size.pct": "{n}%", "size.pp": "{n} percentage points",
    "size.contracts": "{n}k contracts", "size.points": "{n} points", "level.k": "{n}k",
    # dates
    "date.dm": "{day} {month}", "date.dmy": "{day} {month} {year}", "date.my": "{month} {year}",
    "date.dm_short": "{day} {mon}", "date.dmy_short": "{day} {mon} {year}",
    "span.days": "{day1}–{day2} {mon}", "span.months": "{day1} {mon1}–{day2} {mon2}",
    # one bullet line (edition.py)
    "bullet.item": "{name} {level}", "bullet.item_month": "{name} {level} in {month}",
    "bullet.unchanged": "unchanged", "bullet.unchanged_from": "unchanged from {month}",
    "bullet.change": "{delta}", "bullet.change_note": "{delta}, {note}",
    "bullet.change_on": "{delta} on {month}", "bullet.change_on_note": "{delta} on {month}, {note}",
    "bullet.bits": "{item} ({bits})", "bullet.bits_sep": "; ", "bullet.sep": " · ",
    "bullet.head": "{head}: {items}", "bullet.head_month": "{head}, {month}: {items}",
    "bullet.head_still": "{head}, unchanged on the week: {items}",
    "bullet.head_month_still": "{head}, {month}, unchanged on the week: {items}",
    "bullet.month": "In {month}: {items}", "bullet.still": "{items}, all unchanged on the week",
    "credit.sep": ", ", "credit.crosses": "{pubs}; crosses calculated", "credit.dated": "{credit} · {span}",
    # charts
    "chart.lead_subtitle": "Past two years.", "chart.credit": "{pubs}; latest {date}",
    "chart.alt": "Line chart: {title}. {subtitle} Latest: {latest}.", "chart.alt_item": "{name} {level}",
    "chart.alt_sep": "; ",
    # section names fixed by the code
    "section.lead": "The week in one number", "section.term": "Term of the week",
    "term.line_month": "This week: {label} {level} in {month} ({pubs})",
    "term.line_day": "This week: {label} {level}, {date} ({pubs})",
    # the plain-text email
    "text.mast": "{name} ({name_hi}) · No. {number} · Week ending {date}", "text.by": "By {author} · {minutes}-minute read",
    "text.web": "Read on the web: {url}", "text.hero": "{hero} · {label}, {when}",
    "text.full_story": "Read the full story: {url}", "text.bullet": "• {text} [{credit}]", "text.more": "{more}: {url}",
    "text.data": "Data: {pubs}.",
    # the HTML email and web page (HTML text)
    "title": "{name} No. {number}: week ending {date}",
    "mast.label": "Weekly &middot; No. {number} &middot; Week ending {date}",
    "email.by": "By {author} &middot; {minutes}-minute read &middot; ", "email.read_web": "Read on the web",
    "email.full_story": "Read the full story &rarr;", "email.web": "Read this issue on the web",
    "email.unsubscribe": "Unsubscribe", "web.by": "By {author}", "web.usual": " &middot; {usual} its usual weekly move",
    "web.all_issues": "All issues", "web.subscribe": "Subscribe free",
    "table.indicator": "Indicator", "table.latest": "Latest", "table.change": "Change", "table.usual": "vs usual",
    "table.usual_title": "The week's change divided by the usual size of a weekly change (three years)",
    "table.range": "52-week range", "table.change_on": "{delta} on {mon}",
    "data.about": "About the data",
    "data.explain": "Change is on the week for daily and weekly data (the latest value against the value a week before "
                    "it) and on the previous month for monthly data. &ldquo;vs usual&rdquo; divides the week&rsquo;s "
                    "change by the standard deviation of the series&rsquo; weekly changes over the past three years: "
                    "about 1&times; is an ordinary week, 2&times; or more an unusual one.",
    "data.held": "Held back this week", "data.terms": "Sources and their terms", "data.held_item": "{label}: {reason}",
    # why the publishing gate held a row back (gate.py)
    "held.licence": "licence: source {source} is '{commercial}' for commercial use and '{redistribution}' for "
                    "redistribution",
    "held.stale": "out of date: last value {date}, {age} days old (limit {limit} days)",
    "held.issue": "open known issue {issue}", "held.catalogue": "{code} is not in the catalogue",
    "held.unreadable": "could not read {code}: {error}", "held.nodata": "no data for {code}",
    "status.yes": "yes", "status.attribution": "attribution", "status.permission": "permission", "status.no": "no",
    "status.unverified": "unverified", "status.inherits": "inherits", "status.missing": "missing",
}

ROW_FIELDS = ("label", "short", "say", "after", "up", "down", "up_noun", "down_noun", "up_note", "down_note", "note",
              "head", "record_high", "record_low", "suffix")
SECTION_FIELDS = ("title", "more", "blurb")
CHART_FIELDS = ("title", "subtitle", "names")
TERM_FIELDS = ("term", "text")
TOP_FIELDS = ("dek", "method", "disclaimer", "name_note")
NATIVE = {"devanagari": "०१२३४५६७८९", "bengali": "০১২৩৪৫৬৭৮৯", "gujarati": "૦૧૨૩૪૫૬૭૮૯",
          "gurmukhi": "੦੧੨੩੪੫੬੭੮੯", "tamil": "௦௧௨௩௪௫௬௭௮௯", "telugu": "౦౧౨౩౪౫౬౭౮౯",
          "kannada": "೦೧೨೩೪೫೬೭೮೯", "malayalam": "൦൧൨൩൪൫൬൭൮൯", "odia": "୦୧୨୩୪୫୬୭୮୯"}
SCRIPTS = {"devanagari": (0x0900, 0x097F), "bengali": (0x0980, 0x09FF), "gurmukhi": (0x0A00, 0x0A7F),
           "gujarati": (0x0A80, 0x0AFF), "odia": (0x0B00, 0x0B7F), "tamil": (0x0B80, 0x0BFF),
           "telugu": (0x0C00, 0x0C7F), "kannada": (0x0C80, 0x0CFF), "malayalam": (0x0D00, 0x0D7F)}
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def indian_grouping(digits: str) -> str:
    """'12345678' -> '1,23,45,678': the last three digits, then pairs."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head] + pairs + [tail])


@dataclass
class Lang:
    code: str = "en"
    text: dict = field(default_factory=lambda: dict(TEXT))
    months: list[str] | None = None            # None: English names from the date itself
    months_short: list[str] | None = None
    digits: str = "latin"
    grouping: str = "western"
    script: str | None = None
    latin_ok: tuple[str, ...] = ()
    overlay: dict = field(default_factory=dict)
    missing: set[str] = field(default_factory=set)

    @property
    def english(self) -> bool:
        return self.code == "en"

    def t(self, key: str, **slots) -> str:
        """A phrase with its slots filled (plain text)."""
        s = self.text.get(key)
        if s is None:
            self.missing.add(f"text.{key}")
            s = TEXT[key]
        return s.format(**slots) if slots else s

    def h(self, key: str, **slots) -> str:
        """The same for HTML: the phrase may hold entities; the slot values are escaped."""
        return self.t(key, **{k: E(str(v)) for k, v in slots.items()})

    def n(self, text: str) -> str:
        """Numbers inside `text` in this language's grouping and digits (English: unchanged)."""
        if self.grouping == "western" and self.digits == "latin":
            return text

        def one(m):
            s = m.group(0)
            if self.grouping == "indian":
                whole, dot, frac = s.replace(",", "").partition(".")
                s = indian_grouping(whole) + dot + frac
            if self.digits == "native" and self.script in NATIVE:
                s = s.translate(str.maketrans("0123456789", NATIVE[self.script]))
            return s
        return NUMBER.sub(one, text)

    def month(self, ts) -> str:
        return f"{ts:%B}" if self.months is None else self.months[ts.month - 1]

    def mon(self, ts) -> str:
        return f"{ts:%b}" if self.months_short is None else self.months_short[ts.month - 1]

    def dm(self, ts) -> str:
        return self.t("date.dm", day=self.n(str(ts.day)), month=self.month(ts))

    def dmy(self, ts) -> str:
        return self.t("date.dmy", day=self.n(str(ts.day)), month=self.month(ts), year=self.n(str(ts.year)))

    def my(self, ts) -> str:
        return self.t("date.my", month=self.month(ts), year=self.n(str(ts.year)))

    def dm_short(self, ts) -> str:
        return self.t("date.dm_short", day=self.n(str(ts.day)), mon=self.mon(ts))

    def dmy_short(self, ts) -> str:
        return self.t("date.dmy_short", day=self.n(str(ts.day)), mon=self.mon(ts), year=self.n(str(ts.year)))

    def apply(self, cfg: dict) -> dict:
        """The settings with this language's words in place of the English ones (English: unchanged). Every English
        text field without a translation is recorded in `missing`."""
        if self.english:
            return cfg
        out = copy.deepcopy(cfg)
        ov = self.overlay

        def merge(target: dict, fields, source: dict, where: str):
            for f in fields:
                if f in target:
                    if f in source:
                        target[f] = source[f]
                    else:
                        self.missing.add(f"{where}.{f}")

        merge(out, TOP_FIELDS, ov.get("top", {}), "top")
        for rc in out.get("row", []):
            key = rc.get("key", rc["code"])
            merge(rc, ROW_FIELDS, ov.get("row", {}).get(key, {}), f"row.{key}")
        for sc in out.get("section", []):
            merge(sc, SECTION_FIELDS, ov.get("section", {}).get(sc["id"], {}), f"section.{sc['id']}")
        counts: dict[str, int] = {}
        for ch in out.get("chart", []):
            counts[ch["section"]] = counts.get(ch["section"], 0) + 1
            cid = f"{ch['section']}-{counts[ch['section']]}"
            merge(ch, CHART_FIELDS, ov.get("chart", {}).get(cid, {}), f"chart.{cid}")
        for t in out.get("term", []):
            merge(t, TERM_FIELDS, ov.get("term", {}).get(t["code"], {}), f"term.{t['code']}")
        return out


EN = Lang()


def load(code: str, folder=CONFIG_DIR) -> Lang:
    """A language from its overlay file (English needs none)."""
    if code == "en":
        return Lang()
    with open(folder / f"newsletter.{code}.toml", "rb") as f:
        ov = tomllib.load(f)
    return from_overlay(code, ov)


def from_overlay(code: str, ov: dict) -> Lang:
    meta, months = ov.get("meta", {}), ov.get("months", {})
    lang = Lang(code=code, text=dict(ov.get("text", {})), months=months.get("full"), months_short=months.get("short"),
                digits=meta.get("digits", "latin"), grouping=meta.get("grouping", "indian"), script=meta.get("script"),
                latin_ok=tuple(meta.get("latin_ok", ())), overlay=ov)
    lang.missing |= {f"text.{k}" for k in TEXT if k not in lang.text}
    if lang.months is None or len(lang.months) != 12:
        lang.missing.add("months.full")
        lang.months = None                          # English names stand in
    if lang.months_short is None or len(lang.months_short) != 12:
        lang.missing.add("months.short")
        lang.months_short = None
    for k in lang.missing:
        if k.startswith("text."):
            lang.text[k[5:]] = TEXT[k[5:]]          # the English phrase stands in; the language will not be sent
    return lang
