"""Nishkarsh (country_data/newsletter): the publishing gate, the edition's figures and the rendered letter.

Run: ../venv/bin/python -m unittest tests.test_newsletter   (from the repository root)
"""
import re
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd

DAY = date(2026, 12, 19)
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"


class GateTest(unittest.TestCase):
    """Uses the real config/licences.toml and config/known_issues.toml."""

    def setUp(self):
        from country_data.newsletter.gate import Gate
        self.gate = Gate(DAY)

    def check(self, code, source, last, freq="D", **kw):
        return self.gate.check(NS(code=code, source=source, freq=freq), last, **kw)

    def test_licence(self):
        self.assertTrue(self.check("USA.YLD.10Y_D", "fedh15", "2026-12-15").ok)
        self.assertIn("licence", self.check("USA.IDX.SPX", "yahoo", "2026-12-18").reason)
        self.assertIn("inherits", self.check("IND.SPR.10Y_UST", "derived", "2026-11-30", "M").reason)
        self.assertIn("unverified", self.check("IND.YLD.10Y", "oecd", "2026-11-30", "M").reason)

    def test_freshness(self):
        self.assertIn("out of date", self.check("EMU.RATE.EONIA", "ecb", "2021-12-31").reason)
        self.assertTrue(self.check("USA.COT.UST10Y_NET", "cot", "2026-12-08").ok)        # weekly source: 14 days
        self.assertFalse(self.check("USA.COT.UST10Y_NET", "cot", "2026-12-01").ok)
        self.assertTrue(self.check("IND.RATE.POLICY", "bis", "2026-09-30", "M").ok)
        self.assertFalse(self.check("IND.RATE.POLICY", "bis", "2026-09-30", "M", max_age=45).ok)

    def test_open_known_issue_holds_a_series_back(self):
        v = self.check("IND.CPI.M_YOY", "bisbulk", "2026-11-30", "M")
        self.assertFalse(v.ok)
        self.assertIn("ind-bis-long-cpi-is-wpi", v.reason)


def _fake():
    """Four years of a yield with a +40 bp jump 20 weeks ago and +25 bp this week, a rupee at a record, and a
    Yahoo index that the gate must hold back."""
    idx = pd.bdate_range(end="2026-12-15", periods=1040)
    rng = np.random.default_rng(0)
    y = 4.0 + rng.normal(0, 0.003, len(idx)).cumsum() * 0.2
    jump = idx[-100]                                     # about 20 weeks before the end
    y[idx >= jump] += 0.40
    y[-3:] += 0.25
    inr = np.linspace(70, 92, len(idx)) + rng.normal(0, 0.05, len(idx))
    inr[-1] = inr[:-1].max() + 0.01                    # a record, by a small move
    series = {"USA.YLD.10Y_D": pd.Series(y, idx), "IND.FXB.USDINR": pd.Series(inr, idx),
              "USA.IDX.SPX": pd.Series(np.linspace(4000, 6000, len(idx)), idx)}
    specs = {"USA.YLD.10Y_D": NS(code="USA.YLD.10Y_D", source="fedh15", freq="D"),
             "IND.FXB.USDINR": NS(code="IND.FXB.USDINR", source="bisxru", freq="D"),
             "USA.IDX.SPX": NS(code="USA.IDX.SPX", source="yahoo", freq="D")}
    return NS(catalogue=specs, series=lambda code: series[code]), jump


CFG = {
    "name": "Nishkarsh", "name_hi": "निष्कर्ष", "author": "Test Author", "dek": "A test dek",
    "web_base": "https://example.org/n", "first_issue": DAY, "name_note": "A note on the name.",
    "method": "Method text.", "disclaimer": "Not advice.",
    "publishers": {"fedh15": "Federal Reserve H.15", "bisxru": "BIS"},
    "section": [{"id": "india", "title": "India", "more": "More on India", "blurb": "b"},
                {"id": "rates", "title": "Rates", "more": "More on rates", "blurb": "b"}],
    "row": [
        {"section": "india", "code": "IND.FXB.USDINR", "label": "Rupee per US dollar", "style": "fx", "prefix": "₹",
         "say": "The rupee", "up": "weakened", "down": "strengthened", "lead": True,
         "record_high": "the weakest on record, in data from {start}"},
        {"section": "rates", "code": "USA.YLD.10Y_D", "label": "US 10-year yield", "style": "rate",
         "say": "The US 10-year yield", "lead": True},
        {"section": "rates", "code": "USA.IDX.SPX", "label": "S&P 500 index", "style": "index"},
    ],
    "chart": [{"section": "rates", "title": "Yields and stocks", "subtitle": "s",
               "codes": ["USA.YLD.10Y_D", "USA.IDX.SPX"], "names": ["Yield", "Stocks"], "months": 12, "email": True}],
    "term": [{"term": "Yield", "code": "USA.YLD.10Y_D", "text": "What a bond pays a year."}],
}


def _strings(x):
    if isinstance(x, dict):
        return [s for v in x.values() for s in _strings(v)]
    if isinstance(x, list):
        return [s for v in x for s in _strings(v)]
    return [x] if isinstance(x, str) else []


def _numbers(text: str) -> set[str]:
    return {m.replace(",", "").replace("−", "-").lstrip("+")
            for m in re.findall(r"[−+-]?\d[\d,]*(?:\.\d+)?", text)}


class EditionTest(unittest.TestCase):
    def setUp(self):
        from country_data.newsletter import edition
        self.data, self.jump = _fake()
        self.ed = edition.build(self.data, DAY, CFG)

    def test_lead_is_the_most_unusual_move_with_its_history(self):
        ed = self.ed
        self.assertEqual(ed.lead.key, "USA.YLD.10Y_D")
        self.assertFalse(ed.quiet)
        self.assertEqual(ed.lead.delta, "+25 bp")
        self.assertIn("its largest weekly rise since the week to", ed.lead_text)
        self.assertTrue(pd.Timedelta(0) <= ed.lead.since - self.jump < pd.Timedelta(days=7))
        self.assertIn(f"in data from {self.data.series('IND.FXB.USDINR').index[0].year}", ed.rows["IND.FXB.USDINR"].record)

    def test_held_back_rows_are_listed_and_never_drawn(self):
        ed = self.ed
        self.assertEqual([label for label, _ in ed.held], ["S&P 500 index"])
        self.assertIn("licence", ed.held[0][1].reason)
        from country_data.newsletter.edition import _chart
        chart = _chart(CFG["chart"][0], ed.rows)
        self.assertEqual([ln["row"].key for ln in chart["lines"]], ["USA.YLD.10Y_D"])
        self.assertEqual(ed.sections[1]["charts"], [])  # what is left is the lead's own series, drawn at the top

    def test_the_letter_prints_only_recorded_figures(self):
        from country_data.newsletter import render
        ed = self.ed
        links = render.Links(ed, None)
        plain = render.text(ed, links)
        html = render.email_html(ed, links, 2)
        self.assertNotIn("S&P", plain + html)
        self.assertEqual(plain.strip().splitlines()[-1], CFG["name_note"])
        self.assertIn('href="index.html#rates"', html)
        self.assertIn("https://example.org/n/2026-12-19/#rates", render.text(ed, render.Links(ed, "https://example.org/n")))
        left = re.sub(r"(?m)https?://\S+|index\.html\S*|No\. \d+|\d+-minute read|^\d{2}  ", " ", plain)
        left = re.sub(rf"\b\d{{1,2}}(?:–\d{{1,2}})? (?:{MONTHS})[a-z]*(?: \d{{4}})?", " ", left)
        allowed = set().union(*(_numbers(f) for f in ed.figures), *(_numbers(s) for s in _strings(CFG)))
        self.assertEqual(_numbers(left) - allowed, set())

    def test_a_chart_without_an_image_is_left_out_of_the_email(self):
        from country_data.newsletter import render
        links = render.Links(self.ed, None)
        self.assertIn('src="charts/lead.png"', render.email_html(self.ed, links, 2, drawn={"lead"}))
        html = render.email_html(self.ed, links, 2, drawn=set())
        self.assertNotIn("<img", html)
        self.assertIn('href="index.html#lead"', html)

    def test_chart_svg_labels_the_line_end(self):
        from country_data.newsletter import charts
        chart = self.ed.lead_chart
        svg, frame = charts.line_svg(chart["lines"], hover=True)
        self.assertIn("<polyline", svg)
        self.assertIn(self.ed.lead.level, svg)
        self.assertEqual(len(frame["lines"][0]["t"]), len(chart["lines"][0]["series"]))

    def test_edition_is_dated_saturday(self):
        from country_data.newsletter.edition import edition_day
        self.assertEqual(edition_day(date(2026, 12, 18)), DAY)
        self.assertEqual(edition_day(DAY), DAY)


if __name__ == "__main__":
    unittest.main()


class _Built(unittest.TestCase):
    """One fake issue, rendered as the weekly job renders it."""

    def setUp(self):
        import tempfile
        from country_data.newsletter import charts, edition, render
        self.data, _ = _fake()
        self.ed = edition.build(self.data, DAY, CFG)
        self.links = render.Links(self.ed, None)
        self.plain = render.text(self.ed, self.links)
        self.email = render.email_html(self.ed, self.links, 2, drawn=set(), kit=True)
        svgs = {n: charts.line_svg(c["lines"], hover=True) for n, c in render.all_charts(self.ed)}
        self.web = render.web_html(self.ed, svgs, self.links)
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def errors(self, **kw):
        from country_data.newsletter import checks
        args = dict(ed=self.ed, plain=self.plain, email=self.email, web=self.web, folder=self.folder, min_rows=1)
        args.update(kw)
        return [c for c in checks.run(**args) if c["level"] == "error"]


class ChecksTest(_Built):
    def test_a_clean_issue_passes(self):
        self.assertEqual(self.errors(), [])

    def test_each_failure_stops_the_send(self):
        self.assertEqual(self.errors(min_rows=99)[0]["check"], "figures")
        self.assertEqual(self.errors(email=self.email + " " * 96_000)[0]["check"], "size")
        self.assertEqual(self.errors(web=self.web.replace("Not advice.", ""))[0]["check"], "disclaimer")
        self.assertEqual(self.errors(plain=self.plain + "\n4.44%")[0]["check"], "ledger")
        self.assertEqual(self.errors(email=self.email.replace('href="index.html#rates"', 'href="index.html#nope"'))[0]
                         ["check"], "links")

    def test_compliance_scan_covers_the_owners_note_but_not_the_disclaimer(self):
        self.ed.notes["opening"] = "Time to buy INE002A01018 before the Fed."
        found = self.errors()
        self.assertEqual({c["check"] for c in found}, {"compliance"})
        self.assertTrue(any("ISIN" in c["message"] for c in found) and any("advice" in c["message"] for c in found))
        self.ed.notes.clear()
        self.ed.cfg = {**CFG, "disclaimer": "Not a recommendation to buy or sell any security."}
        from country_data.newsletter import render
        plain = render.text(self.ed, self.links)
        self.assertEqual(self.errors(plain=plain, email=render.email_html(self.ed, self.links, 2, set(), kit=True),
                                     web=self.web.replace("Not advice.", self.ed.cfg["disclaimer"])), [])


class AdviceWordsTest(unittest.TestCase):
    def test_macro_words_pass_and_advice_does_not(self):
        from country_data.newsletter.checks import ADVICE
        for fine in ("a bond sell-off", "buy-side demand", "the selloff", "a buyback", "sellers outnumbered"):
            self.assertIsNone(ADVICE.search(fine), fine)
        for advice in ("buy gold now", "Sell.", "time to accumulate", "a price target of 25,000"):
            self.assertIsNotNone(ADVICE.search(advice), advice)


class SecurityPolicyTest(_Built):
    def test_web_edition_allows_only_its_own_script_and_style(self):
        import base64
        import hashlib
        from country_data.newsletter import render
        sha = lambda t: base64.b64encode(hashlib.sha256(t.encode()).digest()).decode()
        policy = re.search(r'Content-Security-Policy" content="([^"]+)"', self.web).group(1)
        self.assertIn(f"script-src 'sha256-{sha(render.HOVER_JS)}'", policy)
        self.assertIn(f"style-src 'sha256-{sha(render.WEB_CSS)}'", policy)
        self.assertIn(f"<script>{render.HOVER_JS}</script>", self.web)
        self.assertNotIn('style="', self.web)          # inline style attributes would be blocked
        self.assertIn("{{ unsubscribe_url }}", self.email)
        self.assertIn("{{ address }}", self.email)


class ControlsTest(unittest.TestCase):
    def issue(self, title, body="", login="owner", pr=False, created="2026-12-18T10:00:00Z"):
        i = {"title": title, "body": body, "user": {"login": login}, "created_at": created}
        if pr:
            i["pull_request"] = {}
        return i

    def test_only_the_owners_issues_for_that_date_count(self):
        from country_data.newsletter.controls import NOTE_WORDS, from_issues
        issues = [self.issue("HOLD 2026-12-19", login="stranger"), self.issue("NOTE 2026-12-19", "Hello readers."),
                  self.issue("HOLD 2026-12-26"), self.issue("hold 2026-12-19", pr=True)]
        self.assertEqual(from_issues(issues, "Owner", DAY), {"hold": False, "opening": "Hello readers.", "dropped": None})
        self.assertTrue(from_issues(issues + [self.issue(" hold 2026-12-19 ")], "owner", DAY)["hold"])
        long = from_issues([self.issue("NOTE 2026-12-19", "word " * (NOTE_WORDS + 1))], "owner", DAY)
        self.assertIsNone(long["opening"])
        self.assertIn("words", long["dropped"])


class SiteTest(unittest.TestCase):
    def test_publish_is_idempotent_and_writes_archive_feed_and_sitemap(self):
        import tempfile
        import xml.etree.ElementTree as ET
        from country_data.newsletter import site
        with tempfile.TemporaryDirectory() as tmp:
            issue, root = Path(tmp) / "issue", Path(tmp) / "site"
            (issue / "charts").mkdir(parents=True)
            (issue / "index.html").write_text("<p>issue</p>")
            (issue / "charts" / "lead.png").write_bytes(b"png")
            (issue / "edition.json").write_text("{}")
            meta = {"date": "2026-12-19", "number": 1, "title": "Nishkarsh No. 1: A & B", "summary": "Rates rose.",
                    "url": "https://example.org/n/2026-12-19/"}
            self.assertTrue(site.publish(issue, root, meta, CFG))
            self.assertFalse(site.publish(issue, root, meta, CFG))
            self.assertTrue((root / "2026-12-19" / "charts" / "lead.png").exists())
            self.assertFalse((root / "2026-12-19" / "edition.json").exists())
            feed = ET.parse(root / "feed.xml").getroot()
            self.assertEqual(len(feed.findall("{http://www.w3.org/2005/Atom}entry")), 1)
            self.assertIn("https://example.org/n/2026-12-19/", (root / "sitemap.xml").read_text())
            self.assertIn("A &amp; B", (root / "index.html").read_text())


class KitTest(unittest.TestCase):
    def test_payload_needs_kits_tags_and_a_draft_has_no_send_time(self):
        from country_data.newsletter import kit
        with self.assertRaises(kit.KitError):
            kit.payload("s", "<p>no tags</p>", "p", None)
        body = kit.payload("s", "<p>{{ unsubscribe_url }} {{ address }}</p>", "p" * 200, None, "7", '{"all": []}')
        self.assertIsNone(body["send_at"])
        self.assertEqual((body["email_template_id"], len(body["preview_text"])), (7, 140))
        self.assertEqual(body["subscriber_filter"], {"all": []})

    def test_an_issue_counts_as_sent_whatever_its_figure(self):
        from country_data.newsletter.kit import already_sent
        kit_has = {"Nishkarsh No. 3: US 10-year Treasury yield +18 bp", "[Preview] Nishkarsh No. 4: Rupee +0.4%"}
        self.assertTrue(already_sent(kit_has, "Nishkarsh No. 3:"))
        self.assertFalse(already_sent(kit_has, "Nishkarsh No. 4:"))
        self.assertFalse(already_sent(kit_has, "Nishkarsh No. 30:"))     # No. 3 is not No. 30


class FetchTest(unittest.TestCase):
    def test_transient_failures_are_retried_and_a_refusal_never_is(self):
        import tempfile
        from unittest import mock
        import requests
        from country_data.newsletter import fetch

        def refusal(code):
            r = requests.Response()
            r.status_code, r.url = code, "https://www.federalreserve.gov/x"
            return requests.HTTPError(response=r)

        calls, waits = [], []

        def flaky(source_code, kind=""):
            calls.append(source_code)
            if len(calls) < 3:
                raise refusal(503)
            return pd.Series([4.0, 4.1], index=pd.to_datetime(["2026-12-14", "2026-12-15"]))

        self.assertEqual(fetch.needed(CFG), ["IND.FXB.USDINR", "USA.YLD.10Y_D", "USA.IDX.SPX"])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(fetch.FETCHERS, {"fedh15": flaky}):
            out = fetch.fetch(["USA.YLD.10Y_D"], Path(tmp), log=lambda *_: None, sleep=waits.append)
            self.assertEqual((out, len(calls), waits), ({"USA.YLD.10Y_D": "ok"}, 3, [10, 30]))

            def refused(source_code, kind=""):
                calls.append(source_code)
                raise refusal(403)
            calls.clear()
            with mock.patch.dict(fetch.FETCHERS, {"fedh15": refused}):
                out = fetch.fetch(["USA.YLD.10Y_D"], Path(tmp), log=lambda *_: None, sleep=waits.append)
            self.assertEqual((out["USA.YLD.10Y_D"], len(calls)), ("HTTP 403 from www.federalreserve.gov", 1))


GOLDEN = Path(__file__).parent / "golden" / "newsletter"


def _render_fixture(lang=None, kit=False, minutes=None):
    """The fixture issue rendered as the weekly job renders it: {name: text} for the preview and published links."""
    from country_data.newsletter import charts, edition, render
    data, _ = _fake()
    ed = edition.build(data, DAY, CFG, lang=lang)
    svgs = {n: charts.line_svg(c["lines"], hover=True, L=ed.lang) for n, c in render.all_charts(ed)}
    out = {}
    for name, base in (("preview", None), ("published", "https://example.org/n")):
        links = render.Links(ed, base)
        out[f"{name}.txt"] = render.text(ed, links, minutes)
        out[f"{name}.email.html"] = render.email_html(ed, links, 2, drawn={"lead"}, kit=kit)
        out[f"{name}.kit.html"] = render.email_html(ed, links, 2, drawn={"lead"}, kit=True)
        out[f"{name}.web.html"] = render.web_html(ed, svgs, links)
    return ed, out


class GoldenTest(unittest.TestCase):
    """The English issue must not change by accident. After an intended change, rewrite the golden files with
    _render_fixture() and review the difference before committing."""

    def test_english_output_matches_the_golden_files(self):
        _, out = _render_fixture()
        for name, text in out.items():
            self.assertEqual(text, (GOLDEN / name).read_text(encoding="utf-8"), name)


def _pseudo_overlay(cfg):
    """A test language: every English word of the catalogue and the settings wrapped in ⟦ ⟧, slots kept."""
    import calendar
    from country_data.newsletter import i18n
    w = (lambda x: [f"⟦{v}⟧" for v in x] if isinstance(x, list) else f"⟦{x}⟧")
    pick = (lambda d, fields: {f: w(d[f]) for f in fields if f in d})
    counts, charts_ov = {}, {}
    for ch in cfg.get("chart", []):
        counts[ch["section"]] = counts.get(ch["section"], 0) + 1
        charts_ov[f"{ch['section']}-{counts[ch['section']]}"] = pick(ch, i18n.CHART_FIELDS)
    return {"meta": {"digits": "latin", "grouping": "western"},
            "text": {k: w(v) for k, v in i18n.TEXT.items()},
            "months": {"full": w(list(calendar.month_name)[1:]), "short": w(list(calendar.month_abbr)[1:])},
            "top": pick(cfg, i18n.TOP_FIELDS),
            "row": {rc.get("key", rc["code"]): pick(rc, i18n.ROW_FIELDS) for rc in cfg["row"]},
            "section": {sc["id"]: pick(sc, i18n.SECTION_FIELDS) for sc in cfg["section"]},
            "chart": charts_ov, "term": {t["code"]: pick(t, i18n.TERM_FIELDS) for t in cfg.get("term", [])}}


def _leftover_english(text: str, html: bool) -> set[str]:
    """Latin-script words outside ⟦ ⟧ (each wrapped phrase removed, innermost first)."""
    from country_data.newsletter import checks
    if html:
        text = re.sub(r"(?s)<h3>⟦Sources and their terms⟧</h3><ul>.*?</ul>", " ", text)   # the publishers' own terms
        text = re.sub(r'(?s)<div style="display:none[^"]*">.*?</div>', " ", text)          # preheader: a cut lead
        text = checks._visible(text)
    while (shorter := re.sub(r"⟦[^⟦⟧]*⟧", " ", text)) != text:
        text = shorter
    return set(re.findall(r"[A-Za-z]+", re.sub(r"https?://\S+|index\.html\S*", " ", text)))


class LanguageTest(unittest.TestCase):
    NAMES = {"Nishkarsh", "Test", "Author", "Federal", "Reserve", "H", "BIS"}

    def setUp(self):
        from country_data.newsletter import i18n
        self.overlay = _pseudo_overlay(CFG)
        self.lang = i18n.from_overlay("xx", self.overlay)

    def test_every_printed_word_comes_from_the_catalogue(self):
        _, out = _render_fixture(self.lang, minutes=2)
        self.assertEqual(self.lang.missing, set())
        for name, text in out.items():
            if not name.endswith("kit.html"):                     # Kit's own {{ tags }} are not text for readers
                self.assertEqual(_leftover_english(text, name.endswith(".html")) - self.NAMES, set(), name)

    def test_a_language_edition_prints_the_english_numbers(self):
        from country_data.newsletter import checks
        _, english = _render_fixture(minutes=2)                   # the English reading time, as the build passes it
        _, mine = _render_fixture(self.lang, minutes=2)
        self.assertEqual(checks.parity(mine["preview.txt"], english["preview.txt"]), [])
        self.assertEqual(checks.parity(checks._visible(mine["published.web.html"]),
                                       checks._visible(english["published.web.html"])), [])

    def test_a_wrong_or_missing_translation_is_caught(self):
        from types import SimpleNamespace as NS
        from country_data.newsletter import checks, i18n
        bad = _pseudo_overlay(CFG)
        bad["text"]["bullet.item"] = "⟦{name} {level} 9⟧"         # a stray figure
        del bad["text"]["bullet.sep"]
        lang = i18n.from_overlay("xx", bad)
        _, en = _render_fixture(minutes=2)
        ed, out = _render_fixture(lang, minutes=2)
        found = checks.language(ed, out["preview.txt"], out["published.web.html"],
                                en["preview.txt"], en["published.web.html"], set())
        self.assertEqual({c["check"] for c in found}, {"translation", "parity"})
        self.assertIn("text.bullet.sep", found[0]["message"])
        hindi = NS(lang=i18n.Lang(code="hi", script="devanagari", latin_ok=("bp",)))
        found = checks.language(hindi, "दर 4.84% (+18 bp) rose", "", "4.84% +18", "", {"BIS"})
        self.assertEqual([c["message"] for c in found if c["check"] == "script"], ["English words in the hi edition: rose"])

    def test_numbers_take_the_languages_grouping_and_digits(self):
        from country_data.newsletter import i18n
        self.assertEqual(i18n.indian_grouping("12345678"), "1,23,45,678")
        hi = i18n.Lang(code="hi", script="devanagari", grouping="indian", digits="native")
        self.assertEqual(hi.n("₹12,34,567.50 and 1,000"), "₹१२,३४,५६७.५० and १,०००")
        self.assertEqual(i18n.Lang(code="hi", grouping="indian").n("1234567"), "12,34,567")
        self.assertEqual(i18n.EN.n("1,234,567"), "1,234,567")
