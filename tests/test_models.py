"""The model panel (country_data/models): rank normalisation and publication lags.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import unittest

import pandas as pd


class MlPanelTest(unittest.TestCase):
    def test_rank_normalise_and_annual_publication_lag(self):
        import numpy as np
        from country_data.models.panel import rank_normalise, _annual_known
        df = pd.DataFrame({"month": ["m"] * 4, "x": [1.0, 2.0, 3.0, None]})
        r = rank_normalise(df, ["x"], ["month"])
        self.assertEqual(r["x"].tolist()[:3], [-1.0, 0.0, 1.0])
        self.assertTrue(np.isnan(r["x"].iat[3]))

        class D:  # a store with one annual series: 2020 value 5, 2021 value 7
            codes = {"X.MAC.CPI"}

            def series(self, code):
                return pd.Series([5.0, 7.0], index=pd.to_datetime(["2020-12-31", "2021-12-31"]))
        months = pd.date_range("2021-01-31", "2022-12-31", freq="ME")
        k = _annual_known(D(), "X.MAC.CPI", months)
        self.assertTrue(np.isnan(k[pd.Timestamp("2021-05-31")]))  # 2020 not yet published
        self.assertEqual(k[pd.Timestamp("2021-07-31")], 5.0)      # known from 30 June 2021
        self.assertEqual(k[pd.Timestamp("2022-07-31")], 7.0)


if __name__ == "__main__":
    unittest.main()
