"""Offline tests: python -m unittest discover -s tests (from the country_data folder)."""
import tempfile
import unittest
from datetime import date
from unittest import mock
from pathlib import Path

import pandas as pd

from country_data import derived
from country_data.catalogue import STAGES, load_countries, load_series, plan, ranked
from country_data.store import Series, Store, clean, quality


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
        self.assertEqual({s.country_iso3 for s in p}, {"USA", "IND"})
        self.assertEqual(p[0].country_iso3, "IND")  # USD/INR and Nifty first: needed by every country

    def test_derived_spreads_come_after_their_inputs(self):
        p = plan(5, self.series, self.countries)
        first_derived = next(i for i, s in enumerate(p) if s.source == "derived")
        self.assertTrue(all(s.source == "derived" for s in p[first_derived:]))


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


if __name__ == "__main__":
    unittest.main()


class ImfTest(unittest.TestCase):
    def test_imf_drops_projection_years(self):
        from country_data.sources import official
        vals = {"FRA": {"2024": 113.1, "2025": 115.0, "2026": 116.2, "2031": 120.0}}
        with mock.patch.object(official, "_imf_indicator", return_value=vals):
            s = official.fetch_imf("FRA:GGXWDG_NGDP", today=date(2026, 12, 2))
        self.assertEqual([d.year for d in s.index], [2024, 2025])
        self.assertEqual(str(s.index[-1].date()), "2025-12-31")


def _yahoo_frame(days, close, div=None):
    idx = pd.DatetimeIndex(pd.to_datetime(days)).tz_localize("Europe/London")
    n = len(days)
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Adj Close": close,
                         "Volume": [1000] * n, "Dividends": div or [0.0] * n, "Stock Splits": [0.0] * n}, index=idx)


class EquityTest(unittest.TestCase):
    def test_minor_units_scale_prices_and_dividends_not_volume(self):
        from country_data import equity
        self.assertEqual(equity.currency_of("GBp", "GBR"), ("GBP", 0.01))
        self.assertEqual(equity.currency_of(None, "SAU"), ("SAR", 1.0))
        prices, actions = equity.split_frames("VOD.L", _yahoo_frame(["2026-01-05", "2026-01-06"], [7000.0, 7100.0],
                                                                     [0.0, 450.0]), 0.01)
        self.assertEqual(prices["close"].tolist(), [70.0, 71.0])
        self.assertEqual(prices["volume"].tolist(), [1000, 1000])
        self.assertEqual(str(prices["date"].iloc[0]), "2026-01-05")  # exchange-local date kept
        self.assertEqual(actions[["dividend", "split"]].values.tolist(), [[4.5, 0.0]])

    def test_universe_keeps_equities_and_flags_foreign_reporting(self):
        from country_data import equity
        quotes = [{"symbol": "AAPL.MX", "quoteType": "EQUITY", "currency": "MXN", "financialCurrency": "USD"},
                  {"symbol": "WALMEX.MX", "quoteType": "EQUITY", "currency": "MXN", "financialCurrency": "MXN"},
                  {"symbol": "NAFTRAC.MX", "quoteType": "ETF", "currency": "MXN"}]
        u = equity.universe_rows("MEX", "MEX", quotes, date(2026, 12, 2))
        self.assertEqual(u["symbol"].tolist(), ["AAPL.MX", "WALMEX.MX"])
        self.assertEqual(u["reports_in_foreign_ccy"].tolist(), [True, False])

    def test_screener_pages_until_total(self):
        from country_data import equity
        pool = [{"symbol": f"S{i}", "quoteType": "EQUITY"} for i in range(600)]
        screen = lambda q, offset, size: {"total": 600, "quotes": pool[offset:offset + size]}
        quotes, total = equity.screen_exchange("JPX", pause=0, screen=screen)
        self.assertEqual((len(quotes), total), (600, 600))

    def test_dropped_tickers_retried_then_recorded_and_resume_skips_fresh(self):
        from country_data import equity
        universe = pd.DataFrame({"symbol": ["A.L", "B.L", "C.L"], "iso3": "GBR", "exchange": "LSE",
                                 "price_scale": 0.01})
        calls = []

        def download(symbols):  # first call drops B.L; C.L never comes back
            calls.append(list(symbols))
            ok = [s for s in symbols if s == "A.L" or (s == "B.L" and len(calls) > 1)]
            return {s: _yahoo_frame(["2026-01-05"], [100.0]) for s in ok}, {"C.L": "delisted"}

        with tempfile.TemporaryDirectory() as d:
            run = equity.fetch_prices(Path(d), universe, ["GBR"], pause=0, download=download, log=lambda m: None)
            self.assertEqual(calls, [["A.L", "B.L", "C.L"], ["B.L", "C.L"]])
            self.assertEqual(run["stored"], 2)
            self.assertEqual(run["missing"], {"C.L": "delisted"})
            calls.clear()
            run2 = equity.fetch_prices(Path(d), universe, ["GBR"], pause=0, download=download, log=lambda m: None)
            self.assertEqual(calls, [["C.L"], ["C.L"]])  # A.L and B.L were fetched today: skipped
            self.assertEqual(run2["skipped_fresh"], 2)
