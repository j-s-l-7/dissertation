"""Checks and completeness (country_data/quality): verification rules and the completion queue.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd


class VerifyTest(unittest.TestCase):
    def test_unit_switch_and_unrecorded_split_are_caught_but_spikes_are_not(self):
        import numpy as np
        from country_data.quality.verify import jump_kinds
        pence = np.array([5.0] * 50 + [500.0] * 50)            # pounds -> pence, holds
        split = np.array([100.0] * 50 + [50.2] * 50)           # 2-for-1 not adjusted, holds
        spike = np.array([100.0] * 50 + [300.0] + [100.0] * 49)  # bad tick, reverts
        self.assertEqual(jump_kinds(pence), (1, 0))
        self.assertEqual(jump_kinds(split), (0, 1))
        self.assertEqual(jump_kinds(spike), (0, 0))
        penny = np.array([0.01] * 50 + [0.02] * 50)            # one tick at a cent is exactly 2x: not a split
        self.assertEqual(jump_kinds(penny), (0, 0))

    def test_adjustment_break_only_away_from_actions(self):
        from country_data.quality.verify import adjustment_breaks
        d = pd.bdate_range("2024-01-01", periods=60)
        close = pd.Series(100.0, index=range(60))
        adj = close * 0.95
        adj[:30] = 90.0  # ratio steps at row 30
        p = pd.DataFrame({"date": d.date, "close": close, "adj_close": adj})
        acts = pd.DataFrame({"date": [d[30].date()], "dividend": [1.0], "split": [0.0]})
        self.assertEqual(adjustment_breaks(p, acts), 0)        # a dividend explains the step
        self.assertEqual(adjustment_breaks(p, acts.iloc[0:0]), 1)  # nothing explains it

    def test_trading_week_is_learned_per_market_and_year(self):
        from country_data.quality.verify import trading_weekdays
        sun_thu = pd.Series([x for x in pd.date_range("2021-01-01", "2021-12-31") if x.weekday() in (6, 0, 1, 2, 3)])
        mon_fri = pd.Series([x for x in pd.date_range("2023-01-01", "2023-12-31") if x.weekday() < 5])
        week = trading_weekdays(pd.concat([sun_thu, mon_fri]))
        self.assertEqual(week[2021], {6, 0, 1, 2, 3})
        self.assertEqual(week[2023], {0, 1, 2, 3, 4})

    def test_return_match_detects_shifted_dates(self):
        from country_data.quality.verify import match_returns
        d = pd.bdate_range("2024-01-01", periods=30)
        rets = [0.01 * ((i % 7) - 3) for i in range(30)]
        yahoo = pd.DataFrame({"symbol": "X.TW", "date": d, "ret": rets})
        same = yahoo.iloc[5:25]
        shifted = yahoo.iloc[5:25].assign(date=lambda x: x["date"] + pd.offsets.BDay(1))  # exchange one day later
        self.assertEqual(match_returns(yahoo, same)["match_lag0"], 1.0)
        r = match_returns(yahoo, shifted)
        self.assertGreater(r["match_lag_minus1"], r["match_lag0"])

    def test_parse_twse_finds_stock_table_by_column_names(self):
        from country_data.quality.verify import parse_twse
        j = {"tables": [{"fields": ["指數", "收盤指數"], "data": [["x", "1"]]},
                        {"fields": ["證券代號", "證券名稱", "收盤價"], "data": [["2330", "台積電", "1,005.00"], ["9999", "x", "--"]]}]}
        self.assertEqual(parse_twse(j), {"2330": 1005.0})


class CompletionTest(unittest.TestCase):
    def test_options_and_failure_classes(self):
        from country_data.quality.completion import NO_DATA, _opt
        args = ["fetch", "--layer", "macro", "rates", "--country", "IND", "USA"]
        self.assertEqual(_opt(args, "--layer"), ["macro", "rates"])
        self.assertEqual(_opt(args, "--country"), ["IND", "USA"])
        self.assertEqual(_opt(args, "--stage"), [])
        self.assertTrue(NO_DATA.search("no rows for IMF CPI IND.CPI.CP01.IX.M"))  # the source has no such series
        self.assertFalse(NO_DATA.search("HTTPSConnectionPool(host='stats.bis.org', port=443): Read timed out."))
        self.assertFalse(NO_DATA.search("503 Server Error: Service Temporarily Unavailable"))  # retried, so waiting

    def test_queue_position_becomes_time(self):
        import time
        from country_data.quality.completion import _queue_status
        q = pd.DataFrame({"iso3": ["A", "B", "A", "B"], "key": ["x/1", "x/2", "x/3", "x/4"]})
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d) / "x"
            sub.mkdir()
            for n in ("1", "3"):
                (sub / f"{n}.json").write_text("{}")
            job = {"pid": 1, "start": time.time() - 60}  # both files written within the job's first minute
            out, row = _queue_status(q, Path(d), ".json", [job], "test")
        self.assertEqual(out["stored"].tolist(), [True, False, True, False])
        self.assertEqual(out["ahead"].tolist()[1::2], [1.0, 2.0])  # pending rows numbered in queue order
        self.assertAlmostEqual(row["per_min"], 2.0, delta=0.2)    # 2 files in about a minute
        self.assertAlmostEqual(out["eta_s"].iat[3], 60.0, delta=6)  # second pending item: 2 / (2 per minute)


if __name__ == "__main__":
    unittest.main()


class QualityScoreTest(unittest.TestCase):
    def test_macro_checks_and_weighted_combination(self):
        from country_data.quality.score import combine, is_coverage_issue, macro_checks
        s = pd.DataFrame({
            "code": ["A.M", "B.M", "C.D", "D.Q"], "country_iso3": "USA", "freq": ["M", "M", "D", "Q"],
            "kind": ["rate_pct", "price_index", "price_index", "macro_indicator"],
            "last_date": ["2026-11-30", "2026-05-31", "2026-12-15", "2026-09-30"],
            "max_gap_days": [31, 31, 4, 400], "non_positive": [3, 0, 2, 0]})
        m = macro_checks(s, date(2026, 12, 16)).set_index("code")
        self.assertEqual(m["timeliness"].tolist(), [True, False, True, True])   # B is 199 days old, monthly limit 95
        self.assertEqual(m["continuity"].tolist(), [True, True, True, False])   # D: a 400-day gap in a quarterly series
        self.assertTrue(m.loc["A.M", "validity"])                                # negative rates are legitimate
        self.assertFalse(m.loc["C.D", "validity"])                               # a price index at or below zero is not
        # a dimension that could not be measured drops out of the denominator
        self.assertAlmostEqual(combine({"a": 1.0, "b": 0.5, "c": None}, {"a": 3, "b": 1, "c": 6}), 0.875)
        self.assertTrue(is_coverage_issue("src-fbil-recaptcha") and is_coverage_issue("ind-no-retail-index"))
        self.assertFalse(is_coverage_issue("ind-pre2010-splits"))


class RunGateTest(unittest.TestCase):
    def test_empty_or_halved_layers_fail_and_network_cause_is_named(self):
        from country_data.quality.run_gate import gate
        t = lambda s: pd.Timestamp(s, tz="UTC")  # noqa: E731
        runs = pd.DataFrame([
            {"run_id": "a0", "selection": "macro", "started_at": t("2026-12-15 02:00"), "stored": 4786, "failed": 641, "network_failed": 0},
            {"run_id": "b0", "selection": "rates", "started_at": t("2026-12-15 02:00"), "stored": 662, "failed": 8, "network_failed": 0},
            {"run_id": "c0", "selection": "credit", "started_at": t("2026-12-15 02:00"), "stored": 31, "failed": 1, "network_failed": 0},
            {"run_id": "a1", "selection": "macro", "started_at": t("2026-12-16 02:00"), "stored": 0, "failed": 5427, "network_failed": 5427},
            {"run_id": "b1", "selection": "rates", "started_at": t("2026-12-16 02:00"), "stored": 300, "failed": 371, "network_failed": 360},
            {"run_id": "c1", "selection": "credit", "started_at": t("2026-12-16 02:00"), "stored": 31, "failed": 1, "network_failed": 0},
        ])
        r = gate(runs, t("2026-12-16 00:30"))
        self.assertEqual(r["status"], "fail")
        self.assertEqual(r["cause"], "network")
        self.assertEqual(sorted(f["layer"] for f in r["layers_failed"]), ["macro", "rates"])
        ok = gate(runs[runs["selection"] == "credit"], t("2026-12-16 00:30"))
        self.assertEqual((ok["status"], ok["cause"]), ("ok", None))
        self.assertEqual(gate(runs, t("2026-12-17 00:00"))["status"], "no runs")


class SchemaTest(unittest.TestCase):
    def test_series_schema_catches_bad_rows(self):
        from country_data.quality.schemas import SERIES, failures
        ok = pd.DataFrame({"code": ["IND.IMF.CPI_YOY"], "country_iso3": ["IND"], "freq": ["M"], "n_obs": [825],
                           "non_positive": [0], "max_gap_days": [31.0], "first_date": ["1958-01-31"],
                           "last_date": ["2026-09-30"], "unit": ["pct"], "source": ["imfsdmx"]})
        self.assertTrue(failures(SERIES, ok).empty)
        bad = pd.concat([ok, ok.assign(code="usa cpi", country_iso3="USA", freq="X", first_date="2027-01-01")],
                        ignore_index=True)
        f = failures(SERIES, bad)
        self.assertEqual(set(f.loc[f["schema_context"] == "Column", "column"]), {"code", "freq"})
        self.assertIn("last_date >= first_date", set(f["check"]))


class RunGateBaselineTest(unittest.TestCase):
    def test_a_weak_retry_fails_against_runs_before_the_failure_and_missing_layers_fail(self):
        from country_data.quality.run_gate import gate
        t = lambda s: pd.Timestamp(s, tz="UTC")  # noqa: E731
        row = lambda rid, sel, when, stored, failed=0: {"run_id": rid, "selection": sel, "started_at": t(when),  # noqa: E731
                                                         "stored": stored, "failed": failed, "network_failed": failed}
        runs = pd.DataFrame([row("a", "macro", "2026-12-15 02:00", 4786), row("b", "macro", "2026-12-16 02:00", 218, 5209),
                             row("c", "macro", "2026-12-16 02:40", 300, 5100), row("d", "rates", "2026-12-16 02:00", 660),
                             row("e", "rates", "2026-12-14 02:00", 662), row("f", "one_off", "2026-12-16 01:00", 5)])
        # the retry at 02:40 is compared with the best recent run (4,786), not the failed one (218)
        r = gate(runs, t("2026-12-16 02:30"))
        self.assertEqual(r["status"], "fail")
        self.assertIn("macro", [f["layer"] for f in r["layers_failed"]])
        # rates ran at 02:00 but not after 02:30: expected, so it fails as "did not run"
        self.assertIn(("rates", "did not run"), [(f["layer"], f["reason"]) for f in r["layers_failed"]])
        self.assertNotIn("one_off", [f["layer"] for f in r["layers_failed"]])  # ran once: not expected again


class RunGateManifestTest(unittest.TestCase):
    def test_runs_for_some_countries_are_not_judged(self):
        import json
        from country_data.quality.run_gate import layer_runs
        with tempfile.TemporaryDirectory() as d:
            for rid, countries, n in (("a", "all", 16), ("b", ["CHN"], 3)):
                Path(d, f"{rid}.json").write_text(json.dumps({"run_id": rid, "selection": "credit_quarterly",
                    "countries": countries, "started_at": "2026-12-18T10:00:00+00:00", "series": [{}] * n, "failures": []}))
            r = layer_runs(Path(d))
        self.assertEqual(r["stored"].tolist(), [16])
