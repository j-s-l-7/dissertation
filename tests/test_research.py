"""Research outputs (country_data/research): the country scorecard and country-pair codes.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import unittest

import pandas as pd


class ScorecardTest(unittest.TestCase):
    def test_scores_follow_thresholds_and_missing_stays_missing(self):
        from country_data.research.scorecard import score
        p = pd.DataFrame({"iso3": ["A", "B"], "year": 2020, "as_of": pd.Timestamp("2021-06-30").date(),
                          "growth": [1.0, -1.0], "growth_accel": [0.5, -0.5], "people": [2.0, None], "politics": [1.0, 12.0],
                          "billionaires": None, "state": [-2.0, 3.0], "geography": [6.0, -6.0], "factories": [0.0, -3.0],
                          "factories_manuf": [2.0, 0.0], "inflation": [-1.0, 2.0], "inflation_change": [0.0, 2.0],
                          "currency": [-15.0, 5.0], "current_account": [1.0, -5.0], "debt": [-3.0, 25.0], "hype_q": [0.2, 0.9]})
        s = score(p).set_index("iso3")
        self.assertEqual(s.loc["A", ["growth", "people", "politics", "state", "geography", "factories", "inflation",
                                     "currency", "debt", "hype"]].tolist(), [1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
        self.assertTrue(pd.isna(s.loc["B", "people"]))  # a missing input is not a neutral score
        self.assertEqual(s.loc["B", "currency"], -1)    # current-account deficit beyond 3% of GDP
        self.assertEqual(s.loc["B", "debt"], -1)

    def test_newey_west_shrinks_t_for_autocorrelated_series(self):
        import numpy as np
        from country_data.research.scorecard import newey_west_t
        x = pd.Series(np.repeat([0.3, 0.1, 0.2, 0.0, 0.25, 0.05], 3))  # strongly overlapping
        plain = x.mean() / (x.std() / np.sqrt(len(x)))
        self.assertLess(newey_west_t(x, 2), plain)


class DyadsTest(unittest.TestCase):
    def test_pairs_map_cow_codes_and_both_orders(self):
        from country_data.research.dyads import _pairs, _both_orders
        df = pd.DataFrame({"c1": [2, 2, 999], "c2": [710, 2, 750], "year": [1950, 1950, 1950], "x": [1, 1, 1]})
        p = _pairs(df, "c1", "c2")
        self.assertEqual(p[["a", "b"]].values.tolist(), [["USA", "CHN"]])  # self-pairs and non-actors dropped
        both = _both_orders(p[["a", "b", "year", "x"]])
        self.assertEqual(sorted(map(tuple, both[["a", "b"]].values.tolist())), [("CHN", "USA"), ("USA", "CHN")])

    def test_west_germany_maps_to_deu(self):
        from country_data.research.dyads import COW_TO_ISO
        self.assertEqual(COW_TO_ISO[260], "DEU")
        self.assertEqual(COW_TO_ISO[255], "DEU")


if __name__ == "__main__":
    unittest.main()
