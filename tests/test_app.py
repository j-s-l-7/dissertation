"""The chat (country_data/app/chat.py): the tool loop, input validation and the missing-key case.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import unittest
from unittest import mock


class ChatTest(unittest.TestCase):
    """The loop and tool plumbing with a fake model: nothing here calls the API."""

    def _msg(self, stop, *blocks):
        from types import SimpleNamespace as NS
        return NS(stop_reason=stop, content=[NS(**b) for b in blocks])

    def _tools(self):
        from country_data.app import chat

        class Fake(chat.Tools):
            def __init__(self):
                self.specs = {t["name"]: t for t in chat.TOOL_SPECS}
                self.calls = []

            def search_series(self, **kw):
                self.calls.append(kw)
                return {"matches": [{"code": "IND.RATE.POLICY", "last": float("nan")}]}
        return Fake()

    def test_tool_round_then_answer(self):
        from country_data.app.chat import run_turn
        tools = self._tools()
        replies = iter([self._msg("tool_use", {"type": "tool_use", "id": "t1", "name": "search_series",
                                               "input": {"query": "policy rate", "country": "IND"}}),
                        self._msg("end_turn", {"type": "text", "text": "IND.RATE.POLICY"})])

        def step(messages):
            yield {"type": "text", "text": "..."}
            yield {"type": "_final", "message": next(replies)}
        messages = [{"role": "user", "content": "India policy rate?"}]
        events = list(run_turn(messages, tools, step))
        self.assertEqual(tools.calls, [{"query": "policy rate", "country": "IND"}])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user", "assistant"])
        result = messages[2]["content"][0]
        self.assertEqual(result["tool_use_id"], "t1")
        self.assertIn('"last":null', result["content"])  # NaN made JSON-safe
        self.assertEqual(events[-1]["type"], "done")

    def test_bad_input_is_an_error_result_and_truncated_calls_never_run(self):
        from country_data.app.chat import run_turn
        tools = self._tools()
        bad = self._msg("tool_use", {"type": "tool_use", "id": "t1", "name": "search_series", "input": {"query": 5}})
        replies = iter([bad, self._msg("end_turn", {"type": "text", "text": "ok"})])
        messages = [{"role": "user", "content": "q"}]
        list(run_turn(messages, tools, lambda m: iter([{"type": "_final", "message": next(replies)}])))
        self.assertTrue(messages[2]["content"][0]["is_error"])
        self.assertEqual(tools.calls, [])
        cut = self._msg("max_tokens", {"type": "tool_use", "id": "t2", "name": "search_series", "input": {"query": "x"}})
        messages = [{"role": "user", "content": "q"}]
        events = list(run_turn(messages, tools, lambda m: iter([{"type": "_final", "message": cut}])))
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(tools.calls, [])
        self.assertEqual(len(messages), 1)  # the cut-off turn is not kept

    def test_validate_and_no_key(self):
        from country_data.app import chat
        spec = {t["name"]: t for t in chat.TOOL_SPECS}["screen_companies"]["input_schema"]
        self.assertIsNone(chat.validate(spec, {"ranges": {"ret_1y": [0.1, None]}, "limit": 10}))
        self.assertIn("<= 50", chat.validate(spec, {"limit": 500}))
        self.assertIn("not a known field", chat.validate(spec, {"filters": {"country": ["JPN"]}}))
        with mock.patch.object(chat, "api_key", return_value=None):
            events = list(chat.chat(chat.Sessions(), self._tools(), None, "hi"))
        self.assertEqual(events[0]["code"], "no_key")


if __name__ == "__main__":
    unittest.main()


class LocalChatTest(unittest.TestCase):
    def test_answers_copy_figures_from_the_tool_result(self):
        from country_data.app.local_chat import compose
        r = {"code": "IND.IMF.CPI_YOY", "name": "Consumer price inflation", "unit": "pct", "frequency": "M",
             "first": ["2010-01-31", 12.0], "last": ["2026-09-30", 5.54], "min": 0.3, "max": 12.0,
             "values": [["2025-08-31", 2.1], ["2025-09-30", 1.62], ["2026-09-30", 5.54]], "source": "imfsdmx"}
        text = compose("get_series", {"code": "IND.IMF.CPI_YOY"}, r)
        self.assertIn("5.54%", text)
        self.assertIn("2026-09-30", text)
        self.assertIn("1.62%", text)                     # the value a year earlier, from the result
        self.assertIn("up by 3.92%", text)
        self.assertIn("imfsdmx", text)

    def test_question_words_and_generic_results(self):
        from country_data.app.local_chat import _words, generic
        self.assertEqual(_words("What is the inflation rate in India?"), "inflation india")
        out = generic("data_coverage", {"coverage": [{"iso3": "IND", "listed": 2796}], "note": "x"})
        self.assertIn("| IND | 2796 |", out)


class ProjectOverviewTest(unittest.TestCase):
    """The Project page's data (country_data/app/project.py): read from files the system writes, never failing."""

    def test_empty_and_filled_data_folders(self):
        import json
        import tempfile
        from pathlib import Path
        from country_data.app.project import overview
        with tempfile.TemporaryDirectory() as tmp:
            data, repo = Path(tmp) / "data", Path(tmp) / "repo"
            (repo / "config").mkdir(parents=True)
            o = overview(data, repo)                       # nothing written yet: every figure is None, nothing raises
            self.assertIsNone(o["database"]["series"])
            self.assertEqual(o["model"]["scores"], [])
            self.assertIsNone(o["newsletter"]["latest"])
            (data / "curated" / "dl" / "slm" / "Qwen3-0.6B").mkdir(parents=True)
            (data / "curated" / "inventory.json").write_text(json.dumps({"series": {"series": 5, "economies": 2}}))
            (data / "curated" / "dl" / "slm" / "Qwen3-0.6B" / "eval.json").write_text(json.dumps(
                {"adapter": {"handwritten": {"n": 70, "full": 0.5, "name": 0.75, "json_valid": 1.0}}}))
            (data / "logs").mkdir()
            (data / "logs" / "supervisor.state").write_text("daily=2026-12-21\ndaily=2026-12-22\nretry_after=0\n")
            (repo / "config" / "project.toml").write_text('summary = "S"\n[[decision]]\ntitle = "T"\ndetail = "D"\n')
            o = overview(data, repo)
            self.assertEqual((o["database"]["series"], o["database"]["economies"]), (5, 2))
            self.assertEqual(o["model"]["scores"][0]["set"], "70 handwritten questions")
            self.assertTrue(o["model"]["scores"][0]["trained"])
            self.assertEqual(o["refresh"]["last_daily"], "2026-12-22")      # the last value of a key wins
            self.assertIsNone(o["refresh"]["paused_until"])
            self.assertEqual((o["summary"], o["decisions"]), ("S", [{"title": "T", "detail": "D"}]))


class FinancialsTest(unittest.TestCase):
    """A US-listed company's annual figures (country_data/app/company_browser.py)."""

    def test_years_missing_from_company_facts_come_from_the_statements(self):
        import tempfile
        from pathlib import Path
        import pandas as pd
        from country_data.app.company_browser import Financials
        with tempfile.TemporaryDirectory() as d:
            usa = Path(d) / "curated" / "equity" / "exchange" / "USA"
            usa.mkdir(parents=True)
            facts = pd.DataFrame({"cik": ["1", "2"], "metric": "revenue", "end": ["2024-12-31", "2025-12-27"], "val": [10.0, 5.0],
                                  "unit": "USD", "concept": "Revenue", "form": ["20-F", "10-K"], "filed": ["2025-04-03", "2026-02-01"]})
            facts.to_parquet(usa / "sec_annual.parquet")
            pd.DataFrame({"cik": ["1", "2"], "name": ["PETROBRAS", "APPLE"], "tickers": ["PBR", "AAPL"]}).to_parquet(usa / "sec_companies.parquet")
            pd.DataFrame({"cik": ["1", "1", "2"], "metric": "revenue", "end": ["2024-12-31", "2025-12-31", "2025-12-31"],
                          "value": [10.0, 12.0, 5.0], "uom": "USD", "tag": "Revenue", "form": ["20-F", "20-F", "10-K"],
                          "filed": ["2025-04-03", "2026-04-09", "2026-02-01"]}).to_parquet(usa / "sec_fsds_annual.parquet")
            f = Financials(Path(d))
            self.assertEqual({e: v["value"] for e, v in f.annual("PBR")["metrics"]["revenue"].items()},
                             {"2024-12-31": 10.0, "2025-12-31": 12.0})
            self.assertEqual(f.annual("AAPL")["fiscal_year_ends"], ["2025-12-27"])   # the same year is not shown twice


class CandidatesTest(unittest.TestCase):
    """The Candidates page's data (country_data/app/candidates.py): the hand-kept list with figures from the data."""

    def test_empty_and_filled_data_folders(self):
        import tempfile
        from pathlib import Path
        import pandas as pd
        from country_data.app.candidates import candidates
        with tempfile.TemporaryDirectory() as tmp:
            data, cfg = Path(tmp) / "data", Path(tmp) / "config"
            cfg.mkdir()
            self.assertEqual(candidates(data, cfg)["markets"], [])           # no list yet: nothing raises
            (cfg / "candidates.toml").write_text('as_of = "2026-12-23"\nemerging = ["IND"]\nfrontier = ["KEN"]\n'
                                                 '[notes]\nIND = "home"\n[[excluded]]\niso3 = "PRT"\nreason = "R"\n')
            o = candidates(data, cfg)                                         # no data yet: zero counts, no figures
            self.assertEqual([(m["iso3"], m["category"], m["series"], m["companies"]) for m in o["markets"]],
                             [("IND", "Emerging", 0, 0), ("KEN", "Frontier", 0, 0)])
            self.assertIsNone(o["markets"][0]["newest_price"])
            self.assertEqual(o["excluded"], [{"iso3": "PRT", "name": "PRT", "reason": "R"}])
            cur = data / "curated"
            (cur / "equity" / "prices" / "IND").mkdir(parents=True)
            (cur / "equity" / "prices" / "IND" / "A.parquet").write_bytes(b"")
            today = pd.Timestamp.today().normalize()
            pd.DataFrame({"country_iso3": ["IND", "IND"], "freq": ["D", "Y"], "n_obs": [10, 5],
                          "first_date": ["1990-01-31", "1960-12-31"],
                          "last_date": [today - pd.Timedelta(days=3), today - pd.Timedelta(days=2000)]}
                         ).to_parquet(cur / "series.parquet")
            pd.DataFrame({"symbol": ["A", "B", "C", "D"], "iso3": "IND", "first_date": "1994-11-03", "last_date": "2026-11-05",
                          "extreme_months": 0, "stale": False, "zero_volume_share": [0.0, 0.0, 0.9, 0.0]}
                         ).to_parquet(cur / "equity" / "company_stats.parquet")
            (cur / "verify").mkdir()
            pd.DataFrame({"iso3": "IND", "symbol": ["A", "B", "D"], "date": "2020-01-02", "kind": "split", "ratio": 2.0, "size": "2.00x",
                          "verdict": ["real", "error", "error"], "proven": [False, True, False], "why": "w", "reason": ["r", None, None],
                          "reason_kind": ["market-wide", None, None], "reason_link": None}).to_parquet(cur / "verify" / "jumps.parquet")
            (cfg / "known_issues.toml").write_text("".join(f'[[issue]]\nid = "{i}"\nmarket = "IND"\nstatus = "{s}"\n' for i, s in
                                                   (("ind-a", "open"), ("src-b", "open"), ("ind-c", "screened"), ("ind-d", "fixed"))))
            m = candidates(data, cfg)["markets"][0]
            self.assertEqual((m["series"], m["series_on_time"], m["series_high_freq"], m["first_year"]), (2, 0.5, 1, 1960))
            self.assertEqual((m["companies"], m["newest_price"], m["note"]), (1, "2026-11-05", "home"))
            self.assertEqual((m["suspect"], m["thin"], m["corrected"]), (0.25, 0.25, 1))   # only the unproven error is in doubt
            self.assertEqual((m["open_issues"], m["blocked"], m["handled"]), (["ind-a"], ["src-b"], ["ind-c"]))
            from country_data.app.candidates import jump_list
            jl = jump_list("IND", data)
            self.assertEqual(([j["symbol"] for j in jl["jumps"]], jl["explained"], jl["corrected"]), (["A", "B", "D"], 1, 1))
            self.assertEqual(jump_list("KEN", data)["jumps"], [])
