"""The per-series fetchers (country_data/sources): derived spreads, IMF and World Bank rules.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import tempfile
import unittest
from datetime import date
from unittest import mock
from pathlib import Path

import pandas as pd

from country_data.sources import derived
from country_data.core.store import Series, Store


class DerivedTest(unittest.TestCase):
    def test_spread_aligns_on_common_dates(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d))
            a = Series("AAA.YLD.10Y", "AAA", "yields", "a", "oecd", "x", "pct", "", "M", "yield_pct", "t")
            b = Series("USA.YLD.10Y", "USA", "yields", "b", "oecd", "y", "pct", "", "M", "yield_pct", "t")
            st.write(a, pd.Series([5.0, 6.0], index=pd.to_datetime(["2026-01-31", "2026-02-28"])), "t")
            st.write(b, pd.Series([4.0, 4.5, 4.7], index=pd.to_datetime(["2025-12-31", "2026-01-31",
                                                                         "2026-02-28"])), "t")
            out = derived.compute("AAA.YLD.10Y - USA.YLD.10Y", st, {"AAA.YLD.10Y": a, "USA.YLD.10Y": b})
            self.assertEqual(list(out.round(2)), [0.5, 1.3])  # 5.0-4.5, 6.0-4.7; 2025-12 has no A


class ImfTest(unittest.TestCase):
    def test_imf_drops_projection_years(self):
        from country_data.sources import official
        vals = {"FRA": {"2024": 113.1, "2025": 115.0, "2026": 116.2, "2031": 120.0}}
        with mock.patch.object(official, "_imf_indicator", return_value=vals):
            s = official.fetch_imf("FRA:GGXWDG_NGDP", today=date(2026, 12, 2))
        self.assertEqual([d.year for d in s.index], [2024, 2025])
        self.assertEqual(str(s.index[-1].date()), "2025-12-31")


class WorldBankFallbackTest(unittest.TestCase):
    def test_single_country_call_when_all_countries_gives_latest_only(self):
        from unittest import mock
        from country_data.sources import official
        latest = pd.DataFrame([("USA", "2025", 3.1)], columns=["iso3", "year", "value"])
        full = pd.DataFrame([("USA", str(y), 3.0) for y in range(1960, 2026)], columns=["iso3", "year", "value"])
        with mock.patch.object(official, "_worldbank_indicator", return_value=latest), \
             mock.patch.object(official, "_worldbank_country", return_value=full):
            s = official.fetch_worldbank("USA:MS.MIL.XPND.GD.ZS")
        self.assertEqual(len(s), 66)


if __name__ == "__main__":
    unittest.main()


class RbiBlsTest(unittest.TestCase):
    def test_all_sectors_value_for_the_assessed_quarter(self):
        from country_data.sources.macro import _rbi_quarter_end, rbi_bls_value
        page = ("<p>Table 1: Sector-wise Loan Demand - Net Response</p><table><tr><td>Sector</td><td>Q1:2026-27*</td>"
                "<td>Q2:2026-27</td><td>Q2:2026-27*</td><td>Q3:2026-27</td></tr><tr><td>All Sectors</td><td>32.1</td>"
                "<td>46.7</td><td>37.5</td><td>43.3</td></tr></table><p>Table 2: Loan Terms - Net Response</p>"
                "<table><tr><td>Q1:2026-27*</td><td>Q2:2026-27</td></tr><tr><td>All Sectors</td><td>-3.4</td>"
                "<td>16.7</td></tr></table>")
        self.assertEqual(rbi_bls_value(page, 1, "Q2:2026-27"), 46.7)   # this round's assessment, not the previous one
        self.assertEqual(rbi_bls_value(page, 2, "Q2:2026-27"), 16.7)
        self.assertIsNone(rbi_bls_value(page, 3, "Q2:2026-27"))
        self.assertEqual(str(_rbi_quarter_end("Q2:2026-27").date()), "2026-09-30")
        self.assertEqual(str(_rbi_quarter_end("Q4:2025-26").date()), "2026-03-31")   # January-March of the next year


class GdpNowTest(unittest.TestCase):
    def test_archive_and_current_quarter_join_by_forecast_date(self):
        import openpyxl
        from country_data.sources.macro import gdpnow_series
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.xlsx"
            wb = openpyxl.Workbook()
            a = wb.active
            a.title = "TrackingArchives"
            a.append(["Forecast Date", "Quarter being forecasted", "GDP Nowcast"])
            a.append([pd.Timestamp("2026-10-27"), pd.Timestamp("2026-09-30"), 3.78])
            a.append([pd.Timestamp("2026-10-28"), pd.Timestamp("2026-09-30"), 3.78])
            h = wb.create_sheet("TrackingHistory")
            h.append([None, None, pd.Timestamp("2026-10-29"), pd.Timestamp("2026-12-17")])
            h.append(["Evolution of GDP nowcast", None, None, None])
            h.append(["GDP", "GDP Nowcast", 3.22, 1.47])
            wb.save(p)
            s = gdpnow_series(p)
        self.assertEqual([str(d.date()) for d in s.index], ["2026-10-27", "2026-10-28", "2026-10-29", "2026-12-17"])
        self.assertEqual(float(s.iloc[-1]), 1.47)


class PbcBankersSurveyTest(unittest.TestCase):
    def test_annex_rows_become_quarters(self):
        from country_data.sources.macro import pbc_bs_table
        text = ("单位：% 2025.Q3 34.4 71.1 52.8 56.9 53.9 50.8 52.1 57.7 53.4 64.2 56.0\n"
                "2025.Q4 33.6 68.0 55.5 57.4 53.1 49.2 53.7 59.9 53.1 64.7 58.4WWW.PBC.GOV.CN 4")
        t = pbc_bs_table(text)
        self.assertEqual([str(q) for q in t.index], ["2025Q3", "2025Q4"])
        self.assertEqual(t.loc[pd.Period("2025Q4", freq="Q"), "loan_demand"], 55.5)
        self.assertEqual(t.loc[pd.Period("2025Q4", freq="Q"), "loan_approval"], 53.1)
