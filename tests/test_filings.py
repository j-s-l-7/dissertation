"""Company reports (country_data/filings): SEC submissions and XBRL facts.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import tempfile
import unittest
from pathlib import Path

import pandas as pd


class SecTest(unittest.TestCase):
    def test_parse_submissions_and_facts(self):
        import json, zipfile
        from country_data.filings import sec
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d) / "submissions.zip"
            with zipfile.ZipFile(sub, "w") as z:
                z.writestr("CIK0000000001.json", json.dumps({
                    "name": "Gone Corp", "tickers": [], "exchanges": [], "sic": "2834", "sicDescription": "Pharma",
                    "formerNames": [{"name": "Old Gone Inc"}],
                    "filings": {"recent": {"form": ["10-K", "25-NSE"], "filingDate": ["2019-03-01", "2020-06-01"],
                                           "reportDate": ["2018-12-31", ""], "accessionNumber": ["a", "b"]}}}))
                z.writestr("CIK0000000001-submissions-001.json", json.dumps({
                    "form": ["10-K"], "filingDate": ["2005-03-01"], "reportDate": ["2004-12-31"], "accessionNumber": ["c"]}))
            companies, events = sec.parse_submissions(sub)
            row = companies.iloc[0]
            self.assertEqual((row["cik"], row["first_filing"], row["annual_reports"]), ("0000000001", "2005-03-01", 2))
            self.assertEqual(events["form"].tolist(), ["25-NSE"])
            facts = Path(d) / "companyfacts.zip"
            with zipfile.ZipFile(facts, "w") as z:
                z.writestr("CIK0000000001.json", json.dumps({"cik": 1, "facts": {"us-gaap": {
                    "Assets": {"units": {"USD": [{"end": "2018-12-31", "val": 5e9, "fy": 2018, "fp": "FY", "form": "10-K", "filed": "2019-03-01"}]}},
                    "SomethingElse": {"units": {"USD": [{"end": "2018-12-31", "val": 1}]}}}}}))
            f = sec.parse_facts(facts)
            self.assertEqual(f[["concept", "val", "filed"]].values.tolist(), [["Assets", 5e9, "2019-03-01"]])
            # integers past 2**53 next to decimals once crashed the parquet write
            with zipfile.ZipFile(facts, "a") as z:
                z.writestr("CIK0000000002.json", json.dumps({"cik": 2, "facts": {"us-gaap": {"Assets": {"units": {
                    "USD": [{"end": "2020-12-31", "val": 23352316348000000, "fy": 2020, "filed": "2021-03-01"},
                            {"end": "2021-12-31", "val": 1.5, "fy": 2021, "filed": "2022-03-01"}]}}}}}))
            out = Path(d) / "sec_facts.parquet"
            self.assertEqual(sec.write_facts(facts, out, workers=2, chunks=2, log=lambda m: None), 3)
            self.assertEqual(sorted(pd.read_parquet(out)["cik"].unique()), ["0000000001", "0000000002"])


if __name__ == "__main__":
    unittest.main()
