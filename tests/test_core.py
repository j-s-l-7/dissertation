"""The foundations (country_data/core): the store, the catalogue and the taxonomy.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from country_data.sources import derived
from country_data.core.catalogue import STAGES, load_countries, load_series, plan, ranked
from country_data.core.store import Series, Store, clean, quality


def _series(kind="price_index"):
    return Series("TST.IDX.X", "TST", "indices_broad", "Test", "yahoo", "^X", "pts", "USD", "D", kind, "test")


class CleanTest(unittest.TestCase):
    def test_tz_aware_index_keeps_exchange_date_and_dedupes(self):
        idx = pd.DatetimeIndex(["2026-01-02 00:00", "2026-01-02 00:00", "2026-01-05 00:00"], tz="Asia/Tokyo")
        out = clean(pd.Series([1.0, 2.0, float("nan")], index=idx))
        self.assertEqual([d.date().isoformat() for d in out.index], ["2026-01-02"])
        self.assertEqual(out.iloc[0], 2.0)  # last duplicate wins
        self.assertIsNone(out.index.tz)


class StoreTest(unittest.TestCase):
    def test_merge_counts_revisions_and_new_rows(self):
        with tempfile.TemporaryDirectory() as d:
            st, s = Store(Path(d)), _series()
            st.write(s, pd.Series([1.0, 2.0], index=pd.to_datetime(["2026-01-01", "2026-01-02"])), "t1")
            q = st.write(s, pd.Series([2.5, 3.0], index=pd.to_datetime(["2026-01-02", "2026-01-03"])), "t2")
            self.assertEqual((q["n_obs"], q["new_rows"], q["revised_values"]), (3, 1, 1))
            self.assertEqual(list(st.read(s)), [1.0, 2.5, 3.0])
            meta = st.series_table()
            self.assertEqual(len(meta), 1)
            self.assertEqual(meta.iloc[0]["retrieved_at"], "t2")

    def test_quality_flags_non_positive_only_for_price_kinds(self):
        v = pd.Series([-1.0, 0.0, 5.0], index=pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-10"]))
        self.assertEqual(quality(_series("price_index"), v)["non_positive"], 2)
        self.assertEqual(quality(_series("rate_pct"), v)["non_positive"], 0)
        self.assertEqual(quality(_series(), v)["max_gap_days"], 8)


class CatalogueTest(unittest.TestCase):
    def setUp(self):
        self.countries, self.series = load_countries(), load_series()

    def test_every_series_has_known_country_unique_code_and_staged_layer(self):
        isos = {c.iso3 for c in self.countries}
        staged = {layer for _, layers in STAGES.values() for layer in layers}
        codes = [s.code for s in self.series]
        self.assertEqual(len(codes), len(set(codes)), "duplicate series codes")
        for s in self.series:
            self.assertIn(s.country_iso3, isos, s.code)
            self.assertIn(s.layer, staged, s.code)
            self.assertTrue(s.code.startswith(s.country_iso3 + "."), s.code)

    def test_ranking_puts_usa_first_and_excludes_references(self):
        r = ranked(self.countries)
        self.assertEqual(r[0].iso3, "USA")
        self.assertNotIn("IND", [c.iso3 for c in r])
        self.assertEqual([c.score for c in r], sorted((c.score for c in r), reverse=True))

    def test_plan_keeps_reference_rows_and_filters_countries(self):
        p = plan(1, self.series, self.countries, only={"USA"})
        # references (IND, and WLD for the global volatility indices) always come along with the filtered country
        self.assertEqual({s.country_iso3 for s in p}, {"USA", "IND", "WLD"})
        self.assertIn(p[0].country_iso3, {"IND", "WLD"})  # references first: needed by every country

    def test_derived_spreads_come_after_their_inputs(self):
        p = plan(5, self.series, self.countries)
        first_derived = next(i for i, s in enumerate(p) if s.source == "derived")
        self.assertTrue(all(s.source == "derived" for s in p[first_derived:]))


class TaxonomyTest(unittest.TestCase):
    def test_every_catalogue_series_is_classified(self):
        from country_data.core import taxonomy
        t = taxonomy.table(load_series())  # raises KeyError on any unmapped suffix
        for code, row in t.items():
            for f in ("domain", "category", "subcategory", "instrument", "region", "licence_class"):
                self.assertTrue(row[f] and row[f] != "Unassigned", f"{code}: {f}")

    def test_spot_checks(self):
        from country_data.core import taxonomy
        t = taxonomy.table(load_series())
        self.assertEqual(t["JPN.SEC.ELEC"]["sector"], "Technology")
        self.assertEqual(t["JPN.SEC.ELEC"]["native_scheme"], "TOPIX-17 (ETFs)")
        self.assertEqual(t["HKG.IDX.HSCEI"]["category"], "Broad market index")
        self.assertEqual(t["IND.FX.USDINR"]["subcategory"], "Non-G10, floating or managed")
        self.assertEqual(t["SAU.FX.USDSAR"]["subcategory"], "Pegged to USD")
        self.assertEqual(t["FRA.MAC.GGDEBT"]["gov_level"], "General government")
        self.assertEqual(t["WLD.CMD.GOLD"]["category"], "Precious metals")
        self.assertEqual(t["USA.IDX.SPX"]["licence_class"], "Personal use only (Yahoo)")
        self.assertEqual(t["BRA.MAC.DEBT"]["sub_region"], "Latin America and the Caribbean")


if __name__ == "__main__":
    unittest.main()


class LicencesRegisterTest(unittest.TestCase):
    def test_every_fetcher_has_a_register_entry_with_known_statuses(self):
        from country_data.core.licences import load
        from country_data.sources import FETCHERS
        src, comp = load()
        self.assertEqual(sorted(set(FETCHERS) - set(src["name"])), [])
        allowed = {"yes", "attribution", "permission", "no", "unverified", "inherits"}
        for df in (src, comp):
            self.assertTrue(set(df["commercial"]) <= allowed and set(df["redistribution"]) <= allowed)
        self.assertEqual(src.set_index("name").loc["yahoo", "commercial"], "no")
