"""Checks an issue must pass before it is sent. Any error stops the send (the weekly job fails closed and alerts the
owner); warnings are listed in the owner's preview.

Errors: too few figures passed the gate; a value outside its plausible range; a printed change that does not
recompute from the stored levels; a printed number that is not in the edition's ledger; the email over the size
Gmail shows unclipped; the disclaimer missing from the email, its text part or the web edition; a security
identifier, an exchange ticker or advice wording anywhere in the issue or the owner's note; a link from the email
to a section the web edition does not have; a chart image the email needs but that was not drawn.
Warnings: a move far beyond its usual size (check it is real); fewer figures than the week before.
"""
from __future__ import annotations

import html
import json
import re
from collections import Counter
from pathlib import Path

from country_data.newsletter.edition import WEEK, Edition, change_of, change_text
from country_data.newsletter.i18n import NATIVE

MAX_EMAIL_BYTES = 95_000     # Gmail clips messages above about 102 KB
LARGE_Z = 8.0                # a weekly move above this many usual moves is flagged for a look
RANGES = {"rate": (-5.0, 30.0), "fx": (1e-6, 1e6), "index": (1e-6, 1e5), "gauge": (-10.0, 10.0),
          "usd": (1e-6, 1e6), "contracts": (-1e7, 1e7)}
ISIN = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b")
TICKER = re.compile(r"\b(?:NSE|BSE)\s*[:\-]\s*[A-Z][A-Z0-9&\-]{1,15}\b")
ADVICE = re.compile(r"\b(?:(?:buy|sell)(?![-\w])|accumulate|book(?:ing)? (?:your )?profits?|stop[- ]?loss|price target|"
                    r"target price|multibagger|multi-bagger|guaranteed (?:returns?|profits?|gains?)|sure[- ]shot|"
                    r"must[- ]own|go long|go short)\b", re.I)
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"


LATIN_DIGITS = str.maketrans({d: str(i) for digits in NATIVE.values() for i, d in enumerate(digits)})


def number_list(text: str) -> list[str]:
    """Every number in `text`, normalised: native digits read as Latin, grouping commas and plus signs dropped."""
    return [m.replace(",", "").replace("−", "-").lstrip("+")
            for m in re.findall(r"[−+-]?\d[\d,]*(?:\.\d+)?", text.translate(LATIN_DIGITS))]


def numbers(text: str) -> set[str]:
    return set(number_list(text))


def strings(x) -> list[str]:
    if isinstance(x, dict):
        return [s for v in x.values() for s in strings(v)]
    if isinstance(x, list):
        return [s for v in x for s in strings(v)]
    return [x] if isinstance(x, str) else []


def unledgered(ed: Edition, plain: str) -> set[str]:
    """Numbers in the text part that are neither a recorded figure nor in the settings' own wording (labels such as
    "10-year"), once dates, issue numbers, section numbers, reading time and links are set aside."""
    left = re.sub(r"(?m)https?://\S+|index\.html\S*|No\. \d+|\d+-minute read|^\d{2}  ", " ", plain)
    left = re.sub(rf"\b\d{{1,2}}(?:–\d{{1,2}})? (?:{MONTHS})[a-z]*(?: \d{{4}})?", " ", left)
    left = re.sub(rf"\b(?:{MONTHS})[a-z]* \d{{4}}\b", " ", left)
    allowed = set().union(*(numbers(f) for f in ed.figures), *(numbers(s) for s in strings(ed.cfg)))
    for owner_text in (ed.notes.get("opening"), ed.notes.get("lead")):   # the owner's own words, checked separately
        if owner_text:
            allowed |= numbers(owner_text)
    return numbers(left) - allowed


def _visible(page: str) -> str:
    """The text of a page without its tags, scripts and styles."""
    page = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


def run(ed: Edition, plain: str, email: str, web: str, folder: Path, min_rows: int,
        previous: Path | None = None) -> list[dict]:
    """[{"level": "error" | "warning", "check": ..., "message": ...}] for one built issue."""
    out = []

    def add(level, check, message):
        out.append({"level": level, "check": check, "message": message})

    if len(ed.rows) < min_rows:
        add("error", "figures", f"only {len(ed.rows)} figures passed the gate (at least {min_rows} needed)")
    for r in ed.rows.values():
        lo, hi = r.cfg.get("range") or RANGES.get(r.cfg.get("style", "index"), (-1e12, 1e12))
        if not lo <= r.value <= hi:
            add("error", "range", f"{r.label}: {r.value} is outside {lo}..{hi}")
        if r.history.index[-1] != r.asof or float(r.history.iloc[-1]) != r.value:
            add("error", "recompute", f"{r.label}: the printed level is not the latest stored value")
        if r.change is not None:
            prior = r.history[r.history.index <= r.asof - WEEK] if r.weekly else r.history.iloc[:-1]
            again = change_text(change_of(r.value, float(prior.iloc[-1]), r.kind), r.kind, r.cfg, ed.lang)[0]
            if again != r.delta:
                add("error", "recompute", f"{r.label}: printed change {r.delta!r} recomputes as {again!r}")
        if r.z is not None and abs(r.z) > LARGE_Z:
            add("warning", "large move", f"{r.label}: {r.delta}, {abs(r.z):.1f} times its usual weekly move")
    stray = unledgered(ed, plain) if ed.lang.english else set()     # other languages: parity with English instead
    if stray:
        add("error", "ledger", f"numbers printed that are not recorded figures: {', '.join(sorted(stray))}")
    size = len(email.encode("utf-8"))
    if size > MAX_EMAIL_BYTES:
        add("error", "size", f"email is {size:,} bytes; Gmail clips above about 102 KB (limit {MAX_EMAIL_BYTES:,})")
    disclaimer = ed.cfg["disclaimer"]
    for name, text in (("email text", plain), ("email", _visible(email)), ("web edition", _visible(web))):
        if " ".join(disclaimer.split()) not in " ".join(text.replace(" ", " ").split()):
            add("error", "disclaimer", f"the disclaimer is missing from the {name}")
    texts = {"issue": plain.replace(disclaimer, " "), "web edition": _visible(web).replace(disclaimer, " ")}
    if ed.notes.get("opening"):
        texts["owner's note"] = ed.notes["opening"]
    for name, text in texts.items():
        for pattern, what in ((ISIN, "a security identifier (ISIN)"), (TICKER, "an exchange ticker"),
                              (ADVICE, "advice wording")):
            hits = sorted(set(m.group(0) for m in pattern.finditer(text)))
            if hits:
                add("error", "compliance", f"{what} in the {name}: {', '.join(hits)}")
    ids = set(re.findall(r'\bid="([^"]+)"', web))
    for anchor in sorted(set(re.findall(r'href="[^"#]*#([^"]+)"', email))):
        if anchor not in ids:
            add("error", "links", f"the email links to #{anchor}, which the web edition does not have")
    for src in sorted(set(re.findall(r'<img src="([^"]+)"', email))):
        if not (folder / "charts" / Path(src).name).exists():
            add("error", "images", f"the email shows {src}, which was not drawn")
    if previous and previous.exists():
        before = len(json.loads(previous.read_text(encoding="utf-8")).get("rows", []))
        if len(ed.rows) < before:
            add("warning", "figures", f"{len(ed.rows)} figures this week against {before} last week")
    return out


def parity(text: str, english: str) -> list[str]:
    """Numbers one edition prints more often than the other (each listed once), as a sorted list."""
    a, b = Counter(number_list(text)), Counter(number_list(english))
    return sorted(set((a - b) + (b - a)))


def language(ed: Edition, plain: str, web: str, plain_en: str, web_en: str, names: set[str]) -> list[dict]:
    """Checks for a language edition besides the English ones: every phrase translated, the same numbers as the English
    edition in the letter and on the web page, and no English words left in the text (`names` and the language's
    latin_ok list excepted). An error holds this language only; the English issue goes out regardless."""
    out, L = [], ed.lang
    if L.missing:
        keys = sorted(L.missing)
        out.append({"level": "error", "check": "translation",
                    "message": f"{len(keys)} phrases have no {L.code} translation: {', '.join(keys[:8])}"
                               f"{' ...' if len(keys) > 8 else ''}"})
    for name, mine, theirs in (("letter", plain, plain_en), ("web edition", _visible(web), _visible(web_en))):
        diff = parity(mine, theirs)
        if diff:
            out.append({"level": "error", "check": "parity",
                        "message": f"the {L.code} {name} prints different numbers from the English one: "
                                   f"{', '.join(diff[:10])}"})
    if L.script:
        allowed = {w.lower() for n in names | set(L.latin_ok) for w in re.findall(r"[A-Za-z]+", n)}
        text = re.sub(r"https?://\S+|index\.html\S*", " ", plain + " " + _visible(web))
        stray = sorted({w for w in re.findall(r"[A-Za-z]+", text) if w.lower() not in allowed})
        if stray:
            out.append({"level": "error", "check": "script",
                        "message": f"English words in the {L.code} edition: {', '.join(stray[:12])}"})
    return out
