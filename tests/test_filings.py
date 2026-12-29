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


class EsefLinkTest(unittest.TestCase):
    """European reports to stocks (country_data/filings/esef.py)."""

    def link(self, filers, universe, currency="EUR", traded=None, by_hand=None):
        from country_data.filings.esef import link
        f = pd.DataFrame([(lei, c, names, *(years or ("2020-12-31", "2025-12-31"))) for lei, c, names, years in filers],
                         columns=["lei", "iso3", "names", "first", "last"]).assign(filed_in="GBR")
        f["currencies"] = [[currency]] * len(f)
        u = pd.DataFrame([(*r, "EUR", True) if len(r) == 3 else r for r in universe],
                         columns=["symbol", "iso3", "name", "financial_currency", "anywhere"])
        u["traded_value_3m_usd"] = traded or 1.0
        return link(f, u, by_hand).set_index("lei")["symbol"]

    def test_the_same_company_in_the_registers_words_and_in_yahoos(self):
        pairs = [("SWE", "Aktiebolaget Volvo", "AB Volvo (publ)"), ("GBR", "BP P.L.C.", "BP p.l.c."),
                 ("FRA", "SOCIETE GENERALE", "Société Générale Société anonyme"),
                 ("POL", "JASTRZĘBSKA SPÓŁKA WĘGLOWA SPÓŁKA AKCYJNA", "Jastrzebska Spólka Weglowa S.A."),
                 ("ITA", "ASSICURAZIONI GENERALI SOCIETA' PER AZIONI", "Assicurazioni Generali S.p.A."),
                 ("ITA", "ZIGNAGO VETRO S.P.A. CON LA SIGLA \"Z.V. S.P.A.\"", "Zignago Vetro S.p.A.")]
        got = self.link([(str(i), c, [legal], None) for i, (c, legal, _) in enumerate(pairs)],
                        [(f"S{i}", c, yahoo) for i, (c, _, yahoo) in enumerate(pairs)])
        self.assertEqual(got.to_dict(), {str(i): f"S{i}" for i in range(len(pairs))})

    def test_a_company_listed_in_another_country(self):
        shares = [("AIR.PA", "FRA", "Airbus SE", "EUR", True), ("ORI.KS", "KOR", "Orion Corporation", "KRW", True),
                  ("TTE.PA", "FRA", "TotalEnergies SE", "USD", True), ("9618.HK", "HKG", "JD.com, Inc.", "CNY", True),
                  ("TTE.L", "GBR", "TotalEnergies SE", "USD", False), ("EUROB.AT", "GRC", "Eurobank S.A.", "EUR", True),
                  ("7203.T", "JPN", "Toyota Motor Corporation", "JPY", False)]
        one = lambda country, name, currency, shares=shares: self.link([("x", country, [name], None)], shares, currency)["x"]
        self.assertEqual(one("NLD", "Airbus SE", "EUR"), "AIR.PA")  # registered in the Netherlands
        self.assertTrue(pd.isna(one("FIN", "Orion Oyj", "EUR")))  # another company of that name: it reports in won
        self.assertEqual(one("CHN", "JD.com, Inc.", "CNY"), "9618.HK")
        self.assertEqual(one("FRA", "TotalEnergies SE", "USD"), "TTE.PA")  # at home, not where the report was filed
        self.assertEqual(one("BMU", "TotalEnergies SE", "USD"), "TTE.L")  # not at home: where the report was filed
        self.assertEqual(one("JPN", "TOYOTA MOTOR CORP/", "JPY"), "7203.T")  # a copy only by the classification
        at_home = [("AIR.AS", "NLD", "Airbus SE", "EUR", True), *shares]
        self.assertEqual(one("NLD", "Airbus SE", "EUR", at_home), "AIR.AS")  # its own country comes first
        got = self.link([("1", "GRC", ["EUROBANK S.A."], ("2022-12-31", "2025-12-31")),
                         ("2", "CYP", ["EUROBANK LIMITED"], ("2020-12-31", "2020-12-31"))], shares)
        self.assertEqual((got["1"], pd.isna(got["2"])), ("EUROB.AT", True))  # not even for years the first lacks

    def test_sec_filers_and_their_shares_at_home(self):
        from country_data.filings import sec
        with tempfile.TemporaryDirectory() as d:
            root, usa = Path(d), sec.out_dir(Path(d))
            eq = usa.parents[1]
            usa.mkdir(parents=True)
            shares = [("TM", "USA", "Toyota Motor Corporation", 250, "USD", "JPY"), ("OEC", "USA", "Orion S.A.", 2, "USD", "USD"),
                      ("7203.T", "JPN", "Toyota Motor Corporation", 40000, "JPY", "JPY"), ("LEON.SS", "CHN", "Leon Technology", 9, "CNY", "CNY"),
                      ("ORNBV.HE", "FIN", "Orion Oyj", 150, "EUR", "EUR"), ("SAP.DE", "DEU", "SAP SE", 100, "EUR", "EUR"),
                      ("NXPI", "USA", "NXP Semiconductors N.V.", 60, "USD", "USD"),
                      ("VNX.DE", "DEU", "NXP Semiconductors N.V.", 55, "EUR", "USD")]
            co = pd.DataFrame(shares, columns=["symbol", "iso3", "name", "market_cap", "currency", "financial_currency"])
            co.to_parquet(eq / "company.parquet")
            usd = co["market_cap"] * co["currency"].map({"USD": 1, "JPY": 1 / 160, "EUR": 1.1, "CNY": 0.14})
            pd.DataFrame({"symbol": co["symbol"], "listing_type": "primary", "market_cap_usd": usd.where(co["iso3"] != "FIN")}
                         ).to_parquet(eq / "classification.parquet")
            pd.DataFrame({"symbol": co["symbol"], "traded_value_3m_usd": co["symbol"].map({"NXPI": 500.0}).fillna(1.0)}
                         ).to_parquet(eq / "company_stats.parquet")
            filers = [("1", "TOYOTA MOTOR CORP/", "TM,TOYOF", "JPN"), ("2", "Orion S.A.", "OEC", None),
                      ("3", "Recon Technology, Ltd", "", "CHN"), ("4", "SAP SE", "", "DEU"),
                      ("5", "NXP Semiconductors N.V.", "NXPI", "NLD")]
            pd.DataFrame(filers, columns=["cik", "name", "tickers", "country_iso3"]).assign(n_annual=[5, 5, 5, 0, 5]).to_parquet(
                usa / "sec_foreign_issuers.parquet")
            pd.DataFrame({"cik": ["1", "2", "3", "5"], "form": "20-F", "filed": "2026-06-10"}).to_parquet(
                usa / "sec_foreign_filings.parquet")
            pd.DataFrame({"cik": ["1", "2", "3", "5"], "metric": "total_assets", "end": "2025-12-31",
                          "unit": ["JPY", "EUR", "CNY", "USD"]}).to_parquet(usa / "sec_annual.parquet")
            got = sec.home_links(root, log=lambda m: None).set_index("cik")["symbol"]
        self.assertEqual(got["1"], "7203.T")
        self.assertTrue(pd.isna(got["2"]))  # the drug maker in Helsinki is worth eighty times as much
        self.assertTrue(pd.isna(got["3"]))  # a close name is not enough
        self.assertNotIn("4", got.index)  # no annual report at the SEC
        self.assertTrue(pd.isna(got["5"]))  # its line in Germany is a thin copy of the one in New York

    def test_other_names_find_a_greek_company(self):
        got = self.link([("1", "GRC", ["ΕΘΝΙΚΗ ΤΡΑΠΕΖΑ ΤΗΣ ΕΛΛΑΔΟΣ Α.Ε.", "NATIONAL BANK OF GREECE S.A."], None)],
                        [("ETE.AT", "GRC", "National Bank of Greece S.A.")])
        self.assertEqual(got["1"], "ETE.AT")
        got = self.link([("1", "KOR", ["에스케이텔레콤 주식회사", "SK텔레콤(주)", "SK TELECOM CO., LTD"], None)],
                        [("034730.KS", "KOR", "SK Inc."), ("017670.KS", "KOR", "SK Telecom Co., Ltd.")])
        self.assertEqual(got["1"], "017670.KS")  # not its parent, whose name is what the Korean letters leave over
        got = self.link([("1", "GRC", ["FOURLIS ΑΝΩΝΥΜΗ ΕΤΑΙΡΕΙΑ ΣΥΜΜΕΤΟΧΩΝ"], None)], [("FOYRK.AT", "GRC", "Fourlis Holdings S.A.")])
        self.assertEqual(got["1"], "FOYRK.AT")

    def test_the_line_a_company_mostly_trades_on(self):
        filer = [("1", "BMU", ["JARDINE MATHESON HOLDINGS LIMITED"], None)]
        lines = [("J36.SI", "SGP", "Jardine Matheson Holdings Limited"), ("JAR.L", "GBR", "Jardine Matheson Holdings Limited")]
        self.assertEqual(self.link(filer, lines, traded=[22.0, 0.1])["1"], "J36.SI")
        self.assertEqual(self.link(filer, lines, traded=[22.0, 10.0])["1"], "JAR.L")  # the country of the report comes first
        titan = [("1", "NLD", ["ER Capital N.V.", "Titan N.V."], None)]
        lines = [("TITC.AT", "GRC", "Titan S.A."), ("ERC.AS", "NLD", "ER Capital N.V.")]
        self.assertEqual(self.link(titan, lines, traded=[3.0, 0.0])["1"], "ERC.AS")  # an old name is no reason to move

    def test_yahoos_suffixes_and_the_list_checked_by_eye(self):
        got = self.link([("1", "GBR", ["3I GROUP PLC"], None), ("2", "FRA", ["PLANISWARE"], None), ("3", "SWE", ["SAS AB"], None)],
                        [("III.L", "GBR", "3i Group Ord"), ("PLNW.PA", "FRA", "Planisware SAS"), ("SAS.ST", "SWE", "SAS AB (publ)")])
        self.assertEqual(got[["1", "2", "3"]].tolist(), ["III.L", "PLNW.PA", "SAS.ST"])
        filers = [("A", "FRA", ["L'AIR LIQUIDE SOCIETE ANONYME POUR L'ETUDE DES PROCEDES"], None), ("B", "FRA", ["AIR LIQUIDE"], None)]
        lines = [("AI.PA", "FRA", "Air Liquide SA")]
        self.assertEqual(self.link(filers, lines)["B"], "AI.PA")
        got = self.link(filers, lines, by_hand={"A": "AI.PA", "B": "GONE.PA"})
        self.assertEqual((got["A"], pd.isna(got["B"])), ("AI.PA", True))  # the list wins; a symbol no longer listed is ignored

    def test_a_holding_company_is_not_its_subsidiary_and_the_most_traded_line_wins(self):
        got = self.link([("1", "NLD", ["Heineken N.V."], None), ("2", "NLD", ["Heineken Holding N.V."], None),
                         ("3", "SWE", ["AB Sagax"], None)],
                        [("HEIA.AS", "NLD", "Heineken N.V."), ("HEIO.AS", "NLD", "Heineken Holding N.V."),
                         ("SAGA-B.ST", "SWE", "AB Sagax (publ)"), ("SAGA-D.ST", "SWE", "AB Sagax (publ)")])
        self.assertEqual(got.to_dict(), {"1": "HEIA.AS", "2": "HEIO.AS", "3": "SAGA-B.ST"})

    def test_a_stock_has_one_filer_at_a_time(self):
        got = self.link([("sub", "GBR", ["ROLLS-ROYCE PLC"], None), ("top", "GBR", ["ROLLS-ROYCE HOLDINGS PLC"], None),
                         ("before", "NOR", ["DOF ASA"], ("2020-12-31", "2021-12-31")),
                         ("now", "NOR", ["DOF GROUP ASA"], ("2023-12-31", "2025-12-31")),
                         ("other", "GBR", ["RENEWI LIMITED"], None)],
                        [("RR.L", "GBR", "Rolls-Royce Holdings plc"), ("DOFG.OL", "NOR", "DOF Group ASA"),
                         ("RNWH.L", "GBR", "Renew Holdings plc")])
        self.assertEqual(got.dropna().to_dict(), {"top": "RR.L", "before": "DOFG.OL", "now": "DOFG.OL"})

    def test_company_names_are_asked_for_once(self):
        from unittest import mock
        from country_data.filings import esef
        asked = []

        def get(url, params, **_):
            asked.append(params["filter[lei]"])
            data = [{"id": i, "attributes": {"entity": {"legalName": {"name": f"N{i}"}, "legalAddress": {"country": "NL"}}}}
                    for i in asked[-1].split(",") if i != "gone"]
            return mock.Mock(json=lambda: {"data": data})

        with tempfile.TemporaryDirectory() as d, mock.patch.object(esef.requests, "get", get), mock.patch.object(esef.time, "sleep"):
            saved = Path(d) / "gleif_names.json"
            saved.write_text('{"old": [["Before"], "FR", "2020-01-01"], "new": [["Kept"], "FR", "2999-01-01"]}')
            got = esef.gleif(["a", "gone", "new", "old"], saved)
            self.assertEqual(asked, ["a,gone,old"])
            self.assertEqual((got["a"][:2], got["new"][0], got["old"][0]), ([["Na"], "NL"], ["Kept"], ["Nold"]))
            esef.gleif(["a", "new", "old"], saved)
            self.assertEqual(len(asked), 1)

    def test_the_index_reads_only_the_newest_pages(self):
        from unittest import mock
        from country_data.bulk import downloads
        item = lambda i, day: {"id": i, "attributes": {"country": "SE", "period_end": "2025-12-31", "date_added": day}}
        pages = {"first": ([item("9", "2026-12-17 10:00"), item("8", "2026-12-01 10:00")], "second"),
                 "second": ([item("7", "2026-11-25 09:00"), item("6", "2026-11-10 09:00")], "third")}
        asked = []

        def get(url, **_):
            name = url if url in pages else "first"
            asked.append(name)
            data, more = pages[name]
            return mock.Mock(status_code=200, json=lambda: {"data": data, "links": {"next": more}, "meta": {"count": 4}})

        with tempfile.TemporaryDirectory() as d:
            pd.DataFrame({"id": ["7", "6"], "country": "SE", "date_added": ["2026-11-25 09:00", "2026-11-10 09:00"]}
                         ).to_parquet(Path(d) / "index.parquet")
            with mock.patch.object(downloads.requests, "get", get), mock.patch.object(downloads.time, "sleep"):
                idx = downloads._esef_index(Path(d), lambda m: None)
                self.assertEqual((sorted(idx["id"]), asked), (["6", "7", "8", "9"], ["first", "second"]))
                self.assertEqual(sorted(pd.read_parquet(Path(d) / "index.parquet")["id"]), ["6", "7", "8", "9"])
                pages["second"] = ([], None)  # the site stops answering half way: the saved index stays as it was
                pages["first"] = ([item("10", "2026-12-20 10:00")], "second")
                self.assertEqual(len(downloads._esef_index(Path(d), lambda m: None)), 4)

    def test_large_downloads_stop_on_a_phones_hotspot(self):
        from unittest import mock
        from country_data.equity import exchanges
        from country_data.filings import sec
        answers = {"route": "  interface: en0\n", "ipconfig": "  IsExpensive : TRUE\n"}
        run = lambda cmd, **_: mock.Mock(stdout=answers[cmd[0]])
        with mock.patch("subprocess.run", run):
            self.assertTrue(exchanges.on_hotspot())
            answers["ipconfig"] = "  Security : WPA3_SAE\n"
            self.assertFalse(exchanges.on_hotspot())
            answers["route"] = ""  # no network at all
            self.assertFalse(exchanges.on_hotspot())
        with tempfile.TemporaryDirectory() as d, mock.patch.object(exchanges, "on_hotspot", return_value=True), \
             mock.patch.object(exchanges, "download_resume", side_effect=AssertionError("downloaded on a hotspot")):
            import os
            old = sec.raw_dir(Path(d)) / "submissions.zip"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"old")
            os.utime(old, (0, 0))
            self.assertEqual(sec.download(Path(d), "submissions.zip", log=lambda m: None), old)

    def test_only_reports_newer_than_the_table_are_read(self):
        import json, os
        from country_data.filings import esef
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "raw/esef/json/SE").mkdir(parents=True)
            out = root / "curated/equity/exchange/EUR"
            out.mkdir(parents=True)
            fact = lambda v: json.dumps({"facts": {"a": {"value": v, "dimensions": {
                "concept": "ifrs-full:Assets", "entity": "s:L1", "period": "2026-01-01T00:00:00", "unit": "iso4217:SEK"}}}})
            for i, when in (("1", 1000), ("2", 3000)):
                f = root / f"raw/esef/json/SE/{i}.json"
                f.write_text(fact(i))
                os.utime(f, (when, when))
            pd.DataFrame({"id": ["1", "2"], "country": "SE", "period_end": "2025-12-31", "date_added": "2026-04-01"}
                         ).to_parquet(root / "raw/esef/index.parquet")
            table = out / "esef_annual.parquet"
            pd.DataFrame([{**dict.fromkeys(esef.FACTS, "x"), "filing_id": "1", "value": 1.0}]).to_parquet(table)
            os.utime(table, (2000, 2000))
            quiet = lambda m: None
            self.assertEqual(esef.read_reports(root, log=quiet)["filing_id"].tolist(), ["1", "2"])
            self.assertEqual(esef.read_reports(root, log=quiet)["value"].tolist(), [1.0, 2.0])  # 1 from the table, 2 read
            self.assertEqual(esef.read_reports(root, full=True, log=quiet)["metric"].tolist(), ["total_assets"] * 2)


if __name__ == "__main__":
    unittest.main()
