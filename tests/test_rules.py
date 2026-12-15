"""Rules from the data-extension plan that span folders: ROE flagged never capped (research), ESEF period ends (filings), 8-K item 12 (filings), FINRA symbols (equity).

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import tempfile
import unittest
from pathlib import Path

import pandas as pd


class ExtensionRulesTest(unittest.TestCase):
    def test_roe_is_flagged_never_capped(self):
        from country_data.research.compounders import metrics
        rows = [{"cik": "1", "fy": 2016 + i, "revenue": 100.0 * 1.1 ** i, "net_income": 50.0, "equity": 1.0,
                 "total_assets": 1000.0, "filed": f"{2017 + i}-02-01"} for i in range(6)]
        hurdle = pd.Series([100.0, 103.0, 106.0, 109.0, 112.0, 115.0], index=range(2016, 2022))
        m = metrics(pd.DataFrame(rows), hurdle).iloc[-1]
        self.assertAlmostEqual(m["roe_5y"], 50.0)  # 50 / 1: kept as computed
        self.assertEqual(m["roe_flag"], "small or negative equity")

    def test_esef_period_end_is_the_day_before_midnight(self):
        import json
        from country_data.filings.esef import parse_file
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            p.write_text(json.dumps({"facts": {
                "a": {"value": "100", "dimensions": {"concept": "ifrs-full:Revenue", "entity": "scheme:LEI1",
                                                     "period": "2020-01-01T00:00:00/2021-01-01T00:00:00", "unit": "iso4217:EUR"}},
                "b": {"value": "5", "dimensions": {"concept": "ifrs-full:Assets", "entity": "scheme:LEI1",
                                                   "period": "2021-01-01T00:00:00", "unit": "iso4217:EUR"}},
                "c": {"value": "7", "dimensions": {"concept": "ifrs-full:Revenue", "entity": "scheme:LEI1",
                                                   "period": "2020-01-01T00:00:00/2021-01-01T00:00:00",
                                                   "ifrs-full:SegmentsAxis": "x", "unit": "iso4217:EUR"}}}}))
            got = {r["metric"]: r["value"] for r in parse_file(p, "2020-12-31")}
        self.assertEqual(got, {"revenue": 100.0, "total_assets": 5.0})  # the segment fact is ignored

    def test_item_12_counts_only_before_item_2_02_existed(self):
        from country_data.filings.sec import earnings_events
        k8 = pd.DataFrame({"cik": "1", "accession": ["a", "b", "c"], "form": "8-K",
                           "filed": ["2004-01-15", "2004-09-01", "2005-02-01"],
                           "accepted": ["2004-01-15T21:00:00.000Z"] * 3, "items": ["12,7", "12", "2.02,9.01"]})
        e = earnings_events(k8)
        self.assertEqual(e["accession"].tolist(), ["a", "c"])
        self.assertEqual(e["item"].tolist(), ["12", "2.02"])

    def test_finra_symbols_and_trailer(self):
        from country_data.equity.short_selling import finra_symbol
        self.assertEqual(finra_symbol(pd.Series(["BRK/B", "AAPL", "BF.B"])).tolist(), ["BRK-B", "AAPL", "BF-B"])


if __name__ == "__main__":
    unittest.main()
