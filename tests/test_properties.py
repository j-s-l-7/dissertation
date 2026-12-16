"""Property-based tests (hypothesis): rules that must hold for any input, on the code behind past data incidents.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root; needs the `test` extra)
"""
import unittest

import numpy as np
import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

closes = st.lists(st.floats(min_value=1.0, max_value=5000.0, allow_nan=False), min_size=5, max_size=60)


class AdjustProperties(unittest.TestCase):
    @settings(max_examples=60, deadline=None)
    @given(closes, st.lists(st.tuples(st.integers(1, 59), st.sampled_from([0.5, 0.25, 0.1, 0.99, 0.95])),
                            max_size=4, unique_by=lambda t: t[0]))
    def test_adjustment_keeps_the_last_price_and_only_moves_ex_dates(self, close, events):
        """Backward adjustment (India lake factors): the latest close is untouched, and a daily return changes only
        on an ex-date, where adjusted return = raw return / factor."""
        from country_data.equity.india_lake import adjust
        n = len(close)
        d = pd.bdate_range("2020-01-01", periods=n)
        px = pd.DataFrame({"date": d, "close": close})
        ev = [(i, f) for i, f in events if i < n]
        fac = pd.DataFrame({"ex_date": [d[i] for i, _ in ev], "factor": [f for _, f in ev]})
        adj = adjust(px, fac)
        self.assertAlmostEqual(adj[-1], close[-1], places=9)
        raw_r = np.array(close[1:]) / np.array(close[:-1])
        adj_r = adj[1:] / adj[:-1]
        on_ex = {i: f for i, f in ev}
        for k in range(1, n):
            expect = raw_r[k - 1] / on_ex[k] if k in on_ex else raw_r[k - 1]
            self.assertAlmostEqual(adj_r[k - 1], expect, places=6)


class ConfirmProperties(unittest.TestCase):
    @settings(max_examples=60, deadline=None)
    @given(st.floats(min_value=50, max_value=3000), st.integers(3, 25), st.sampled_from([0.5, 1 / 3, 0.2, 0.1]),
           st.floats(min_value=0.0, max_value=0.6))
    def test_a_bonus_is_applied_only_where_the_price_moved_by_it(self, level, day, factor, other_move):
        """confirm_events: with flat prices and one move, the event lands on that day if the move matches the factor
        (within the tolerance) and nowhere otherwise."""
        from country_data.equity.india_history import CONFIRM_TOL, confirm_events
        d = pd.bdate_range("2009-11-02", periods=30)
        move = factor if other_move < 0.3 else 1 - other_move  # half the cases a matching move, half a fall instead
        close = [level] * day + [level * move] * (30 - day)
        h = pd.DataFrame({"date": d, "close": close, "factor": 1.0})
        out, n = confirm_events(h, pd.DataFrame({"ex_date": [d[day]], "factor": [factor]}))
        matches = abs(move / factor - 1) < CONFIRM_TOL
        self.assertEqual(n, int(matches))
        self.assertEqual(list(out.index[out["factor"] != 1]), [day] if matches else [])


class GateProperties(unittest.TestCase):
    @settings(max_examples=80, deadline=None)
    @given(st.integers(0, 5000), st.integers(0, 5000), st.integers(0, 5000), st.integers(0, 500))
    def test_storing_less_never_turns_a_failure_into_a_pass(self, prev, now, less, failed):
        from country_data.quality.run_gate import gate
        t = lambda s: pd.Timestamp(s, tz="UTC")  # noqa: E731
        def runs(stored):
            return pd.DataFrame([
                {"run_id": "p", "selection": "x", "started_at": t("2026-12-15 02:00"), "stored": prev, "failed": 0, "network_failed": 0},
                {"run_id": "n", "selection": "x", "started_at": t("2026-12-16 02:00"), "stored": stored, "failed": failed, "network_failed": 0}])
        a = gate(runs(now), t("2026-12-16 00:00"))["status"]
        b = gate(runs(max(0, now - less)), t("2026-12-16 00:00"))["status"]
        if a == "fail":
            self.assertEqual(b, "fail")
