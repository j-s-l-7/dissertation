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

    def test_without_dividend_records_only_impossible_steps_count(self):
        """Exchange files carry no dividend records: a step that lowers the previous close may be a dividend and is not
        judged; one that raises it cannot be, and two of them fail the company."""
        import numpy as np
        from country_data.quality.verify import adjustment_breaks, price_checks

        def prices(factor):  # adjusted / raw close, day by day
            d = pd.bdate_range("2026-01-05", periods=len(factor))
            c = np.full(len(factor), 50.0)
            return pd.DataFrame({"date": d, "open": c, "high": c, "low": c, "close": c, "adj_close": c * np.array(factor), "volume": 1.0})
        dividends = prices([0.90] * 3 + [0.92] * 3 + [0.94] * 3 + [0.96] * 3 + [0.97] * 3 + [0.98] * 3 + [0.99] * 3 + [1.0] * 3)
        self.assertEqual(adjustment_breaks(dividends, None), 0)
        self.assertFalse(price_checks(dividends, None, {})["failed"])
        raised = prices([1.10] * 3 + [1.05] * 3 + [1.0] * 3)
        self.assertEqual(adjustment_breaks(raised, None), 2)
        self.assertTrue(price_checks(raised, None, {})["failed"])
        self.assertFalse(price_checks(raised.iloc[3:], None, {})["failed"])    # one step: could be a capital reduction
        consolidated = prices([10.0] * 3 + [1.0] * 3)
        self.assertEqual(adjustment_breaks(consolidated, None), 0)             # a 10-for-1 consolidation is a known cause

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


class JumpsTest(unittest.TestCase):
    """Price jumps (country_data/quality/jumps.py): real moves are kept, proven errors corrected on reading, and a
    correction switches itself off when the source has mended its history."""

    def _prices(self, close, volume=1000.0, wide=()):
        import numpy as np
        c = np.asarray(close, dtype=float)
        v = np.full(len(c), float(volume)) if np.isscalar(volume) else np.asarray(volume, dtype=float)
        hi, lo = c * 1.01, c * 0.99
        for k in wide:
            hi[k], lo[k] = c[k] * 1.3, c[k] * 0.9
        d = pd.bdate_range("2024-01-01", periods=len(c))
        return pd.DataFrame({"symbol": "X", "date": d.date, "open": c, "high": hi, "low": lo, "close": c, "adj_close": c,
                             "volume": v, "available_from": d.date})

    def _judge(self, p, iso3="GBR", splits=(), line=None):
        from country_data.quality import jumps
        other = line

        class Ev:
            nasdaq = {}
            lines = {"X": ["Y"]} if other is not None else {}

            def splits(self, i, s):
                return list(splits)

            def line(self, s):
                return jumps._source(other["date"], other["adj_close"])
        return jumps.judge(pd.DataFrame([{"iso3": iso3, "symbol": "X", **e} for e in jumps.scan(p)]), Ev())

    def _fixed(self, p, judged):
        from country_data.equity.prices import apply_corrections
        from country_data.quality.jumps import corrections
        return apply_corrections(p, list(corrections(judged, {"X"}).itertuples(index=False)))

    def test_real_move_is_kept_with_its_evidence(self):
        vol = [1000.0] * 30 + [60000.0] + [5000.0] * 29                   # doubles on 60 times normal volume, a wide day
        p = self._prices([10.0] * 30 + [20.0] * 30, vol, wide=[30])
        j = self._judge(p)
        self.assertEqual((j["verdict"].tolist(), j["proven"].tolist()), (["real"], [False]))
        self.assertIn("60 times its normal volume", j["why"][0])
        self.assertTrue(self._fixed(p, j).equals(p))

    def test_unit_switch_is_corrected_even_on_a_busy_price_day(self):
        import numpy as np
        true = np.array([10.0] * 30 + [10.8] * 30)                        # +8% on the day the quote switches to pence
        p = self._prices(np.where(np.arange(60) >= 30, true * 100, true))
        j = self._judge(p)
        self.assertEqual((j["kind"].tolist(), j["verdict"].tolist(), j["proven"].tolist()), (["unit"], ["error"], [True]))
        f = self._fixed(p, j)
        self.assertAlmostEqual(f["adj_close"][30] / f["adj_close"][29], 1.08)
        self.assertEqual(f["adj_close"].iloc[-1], p["adj_close"].iloc[-1])    # today's price is never changed

    def test_unit_switch_is_put_right_on_the_side_that_is_wrong(self):
        import numpy as np
        from country_data.equity.prices import apply_corrections
        from country_data.quality.jumps import corrections
        p = self._prices(np.where(np.arange(60) >= 40, 0.10, 10.0))       # the last 20 days are 100 times too low
        j = self._judge(p)
        f = apply_corrections(p, list(corrections(j, {"X"}, {"X"}).itertuples(index=False)))
        self.assertTrue(np.allclose(f["close"], 10.0))

    def test_split_like_error_needs_proof(self):
        p = self._prices([20.0] * 30 + [10.0] * 30)                       # halves on a calm day with normal volume
        j = self._judge(p)
        self.assertEqual((j["verdict"][0], j["proven"][0]), ("error", False))
        self.assertTrue(self._fixed(p, j).equals(p))                      # suspected only: nothing is changed
        for proof in ({"line": self._prices([5.0] * 60)}, {"splits": [("2024-02-12", 2.0)]}, {"iso3": "IND"}):
            j = self._judge(p, **proof)
            self.assertTrue(j["proven"][0], proof)
            f = self._fixed(p, j)
            self.assertEqual(f["adj_close"].nunique(), 1)
            self.assertEqual((f["volume"].iloc[0], f["volume"].iloc[-1]), (2000.0, 1000.0))

    def test_price_nobody_traded_at_is_dropped_and_penny_ticks_are_not_errors(self):
        vol = [1000.0] * 60
        vol[30] = 0.0
        close = [10.0] * 60
        close[30] = 40.0
        p = self._prices(close, vol)
        j = self._judge(p)
        self.assertEqual((j["verdict"][0], j["proven"][0]), ("error", True))
        f = self._fixed(p, j)
        self.assertEqual((len(f), f["adj_close"].max()), (59, 10.0))
        penny = self._prices([1.0] * 30 + [2.0] * 30)                     # shown at 1 and 2 today, traded at 0.005 and 0.01
        self.assertEqual(self._judge(penny, splits=[("2024-12-01", 0.005)])["verdict"].tolist(), ["tick"])

    def test_trade_in_a_share_that_normally_does_not_trade_is_not_an_error(self):
        vol = [0.0] * 60
        vol[30] = 500.0
        j = self._judge(self._prices([10.0] * 30 + [20.0] * 30, vol))
        self.assertEqual((j["verdict"][0], j["proven"][0]), ("thin", False))
        j = self._judge(self._prices([10.0] * 30 + [20.0] * 30, vol), iso3="IND")
        self.assertEqual(j["verdict"][0], "unclear")                      # a doubling is not legal in one day there

    def test_correction_is_skipped_once_the_source_is_mended_and_files_stay_untouched(self):
        import os
        import tempfile
        from pathlib import Path
        from country_data.equity import prices as e
        from country_data.quality.jumps import corrections
        bad, mended = self._prices([20.0] * 30 + [10.0] * 30), self._prices([10.0] * 60)
        fixes = corrections(self._judge(bad, iso3="IND"), {"X"})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = e.price_path(root, "IND", "X")
            f.parent.mkdir(parents=True)
            bad.to_parquet(f, index=False)
            before = e.read_stamp(root, "IND", "X")
            fixes.to_parquet(e.corrections_path(root), index=False)
            self.assertNotEqual(e.read_stamp(root, "IND", "X"), before)   # tables built from it are rebuilt
            self.assertEqual(e.read_prices(root, "IND", "X")["adj_close"].nunique(), 1)
            self.assertEqual(e.read_prices(root, "IND", "X", corrected=False)["adj_close"].nunique(), 2)
            self.assertEqual(pd.read_parquet(f)["adj_close"].nunique(), 2)
            mended.to_parquet(f, index=False)
            os.utime(f, None)
            self.assertTrue((e.read_prices(root, "IND", "X")["adj_close"] == 10.0).all())

    def test_verify_does_not_fail_judged_jumps(self):
        from country_data.quality.verify import price_checks
        p = self._prices([10.0] * 30 + [20.0] * 30)
        day = str(p["date"][30])
        no_actions = pd.DataFrame({"date": [], "dividend": [], "split": []})
        self.assertTrue(price_checks(p, no_actions, {})["failed"])
        self.assertFalse(price_checks(p, no_actions, {}, {day})["failed"])

    def test_announcement_titles(self):
        from country_data.quality.jump_reasons import item_text, title_of
        release = ("EX-99.1\n2\nExhibit 99.1\n\nFOR IMMEDIATE RELEASE\n\nInvestor Relations Contact: Jane Doe (555) 010-0100\n\n"
                   "ACME THERAPEUTICS ANNOUNCES POSITIVE TOPLINE\nRESULTS FROM ITS PHASE 2 TRIAL\n\nBOSTON, May 5, 2026 -- Acme today said")
        self.assertEqual(title_of(release), "Acme Therapeutics Announces Positive Topline Results From Its Phase 2 Trial")
        self.assertIsNone(title_of("FORM 6-K\nREPORT OF FOREIGN PRIVATE ISSUER\nIndicate by check mark whether the registrant files annual reports"))
        broken = "EX-99.1\nAgrify Corporation to Change Its Name to RYTHM,\nInc. Announces Brand Portfolio Acquisition\nCHICAGO, August 28, 2025 -- Agrify"
        self.assertEqual(title_of(broken), "Agrify Corporation to Change Its Name to RYTHM, Inc. Announces Brand Portfolio Acquisition")
        self.assertIsNone(title_of("Accounts receivable - related party 958,971 190,168\nthe Termination of the License\nwe announce that our results"))
        filing = ("UNITED STATES SECURITIES AND EXCHANGE COMMISSION ... Item 8.01 Other Events. On May 5, 2026, Acme received a letter from "
                  "the FDA declining to approve its drug. Acme will ask for a meeting. Item 9.01 Exhibits")
        self.assertEqual(item_text(filing, "8.01"), "On May 5, 2026, Acme received a letter from the FDA declining to approve its drug")
        self.assertIsNone(item_text(filing, "1.01"))

    def test_reasons_rank_topics_and_read_headlines(self):
        from country_data.quality import jump_reasons as r
        got = sorted(r._topics("8-K", "2.02,9.01,1.01"))
        self.assertEqual([c for _, _, c in got], ["2.02", "1.01"])
        self.assertEqual([c for _, _, c in r._topics("SC TO-T", "")], ["SC TO"])
        self.assertEqual(list(r._topics("25-NSE/A", ""))[0][1], "delisting notice")
        self.assertEqual(r._close_utc("2025-12-31"), "2025-12-31T21:00:00")   # 16:00 in New York, winter
        self.assertEqual(r._close_utc("2025-07-01"), "2025-07-01T20:00:00")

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
