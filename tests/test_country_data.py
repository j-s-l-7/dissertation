"""Offline tests: python -m unittest discover -s tests (from the country_data folder)."""
import tempfile
import unittest
from datetime import date
from unittest import mock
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
        from country_data.equity import prices as equity
        self.assertEqual(equity.currency_of("GBp", "GBR"), ("GBP", 0.01))
        self.assertEqual(equity.currency_of(None, "SAU"), ("SAR", 1.0))
        prices, actions = equity.split_frames("VOD.L", _yahoo_frame(["2026-01-05", "2026-01-06"], [7000.0, 7100.0],
                                                                     [0.0, 450.0]), 0.01)
        self.assertEqual(prices["close"].tolist(), [70.0, 71.0])
        self.assertEqual(prices["volume"].tolist(), [1000, 1000])
        self.assertEqual(str(prices["date"].iloc[0]), "2026-01-05")  # exchange-local date kept
        self.assertEqual(actions[["dividend", "split"]].values.tolist(), [[4.5, 0.0]])

    def test_universe_keeps_equities_and_flags_foreign_reporting(self):
        from country_data.equity import prices as equity
        quotes = [{"symbol": "AAPL.MX", "quoteType": "EQUITY", "currency": "MXN", "financialCurrency": "USD"},
                  {"symbol": "WALMEX.MX", "quoteType": "EQUITY", "currency": "MXN", "financialCurrency": "MXN"},
                  {"symbol": "NAFTRAC.MX", "quoteType": "ETF", "currency": "MXN"}]
        u = equity.universe_rows("MEX", "MEX", quotes, date(2026, 12, 2))
        self.assertEqual(u["symbol"].tolist(), ["AAPL.MX", "WALMEX.MX"])
        self.assertEqual(u["reports_in_foreign_ccy"].tolist(), [True, False])

    def test_screener_pages_until_total(self):
        from country_data.equity import prices as equity
        pool = [{"symbol": f"S{i}", "quoteType": "EQUITY"} for i in range(600)]
        screen = lambda q, offset, size: {"total": 600, "quotes": pool[offset:offset + size]}
        quotes, total = equity.screen_exchange("JPX", pause=0, screen=screen)
        self.assertEqual((len(quotes), total), (600, 600))

    def test_dropped_tickers_retried_then_recorded_and_resume_skips_fresh(self):
        from country_data.equity import prices as equity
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
            self.assertEqual(calls, [])  # A.L, B.L fetched today; C.L failed with a named error today
            self.assertEqual((run2["skipped_fresh"], run2["skipped_dead"]), (2, 1))


class ClassifyTest(unittest.TestCase):
    def _u(self, rows):
        return pd.DataFrame(rows, columns=["symbol", "iso3", "name", "financial_currency", "market_cap"])

    def test_swiss_pilot_listing_types(self):
        from country_data.equity.classify import listing_types
        u = self._u([
            ["UBSG.SW", "CHE", "UBS Group AG", "USD", 1.1e11], ["UBS", "USA", "UBS Group AG", "USD", 1.1e11],
            ["NOVN.SW", "CHE", "Novartis AG", "USD", 2.4e11], ["NVS", "USA", "Novartis AG", "USD", 2.4e11],
            ["ABBN.SW", "CHE", "ABB Ltd", "USD", 1.2e11], ["ABB.ST", "SWE", "ABB Ltd", "USD", 1.2e11],
            ["ZURN.SW", "CHE", "Zurich Insurance Group AG", "USD", 9.8e10],
            ["ZFIN.DE", "DEU", "Zurich Insurance Group AG", "USD", 9.8e10],
            ["AAPL", "USA", "Apple Inc.", "USD", 4e12], ["AAPL.SW", "CHE", "Apple Inc.", "USD", 4e12],
            ["APC.DE", "DEU", "Apple Inc.", "USD", 4e12],
            ["XOM", "USA", "Exxon Mobil Corporation", "USD", 5e11],
            ["XOM.SW", "CHE", "ExxonMobil Holdings Corporation", "USD", 5e11],
            ["UNH", "USA", "UnitedHealth Group Incorporated", "USD", 3e11],
            ["UNH.SW", "CHE", "UnitedHealth Group Incorporated", "USD", 3e11],
            ["0R0O.L", "GBR", "UnitedHealth Group Incorporated", "USD", 3e11],
            ["WALMEX.MX", "MEX", "Wal-Mart de México, S.A.B. de C.V.", "MXN", 1e12],
            ["TSMN.MX", "MEX", "Taiwan Semiconductor Manufacturing", "USD", 1e13],
            ["AAPL34.SA", "BRA", "Apple Inc.", "USD", 4e12],
        ])
        lt = listing_types(u).assign(symbol=u["symbol"]).set_index("symbol")
        for s in ["UBSG.SW", "NOVN.SW", "ABBN.SW", "ZURN.SW", "AAPL", "XOM", "UNH", "WALMEX.MX"]:
            self.assertEqual(lt.at[s, "listing_type"], "primary", s)
        for s, prim in [("AAPL.SW", "AAPL"), ("XOM.SW", "XOM"), ("UNH.SW", "UNH"), ("APC.DE", "AAPL"),
                        ("NVS", "NOVN.SW"), ("UBS", "UBSG.SW"), ("ZFIN.DE", "ZURN.SW"), ("0R0O.L", "UNH"),
                        ("AAPL34.SA", "AAPL")]:
            self.assertEqual(lt.at[s, "listing_type"], "secondary", s)
            self.assertEqual(lt.at[s, "primary_symbol"], prim, s)
        self.assertEqual(lt.at["TSMN.MX", "listing_type"], "secondary")

    def test_namesakes_and_a_h_pairs_stay_primary(self):
        from country_data.equity.classify import listing_types
        u = self._u([
            ["RRR", "USA", "Red Rock Resorts, Inc.", "USD", 3e9],
            ["RRR.L", "GBR", "Red Rock Resources Plc", "GBP", 2e6],
            ["WAT", "USA", "Waters Corporation", "USD", 2e10], ["WAT.AX", "AUS", "Waterco Limited", "AUD", 4e7],
            ["601398.SS", "CHN", "Industrial and Commercial Bank of China Limited", "CNY", 3e11],
            ["1398.HK", "HKG", "Industrial and Commercial Bank of China Limited", "CNY", 2.5e11],
        ])
        lt = listing_types(u).assign(symbol=u["symbol"]).set_index("symbol")
        for s in ["RRR", "RRR.L", "WAT", "WAT.AX", "601398.SS", "1398.HK"]:
            self.assertEqual(lt.at[s, "listing_type"], "primary", s)
        self.assertTrue(lt.at["1398.HK", "listing_rule"].startswith("A+H dual listing"))

    def test_usd_reporting_foreign_company_keeps_its_home_line_primary(self):
        from country_data.equity.classify import listing_types
        u = self._u([["BHP", "USA", "BHP Group Limited", "USD", 1.5e11],
                     ["BHP.AX", "AUS", "BHP Group Limited", "USD", 1.5e11]])
        lt = listing_types(u).assign(symbol=u["symbol"]).set_index("symbol")
        self.assertEqual(lt.at["BHP.AX", "listing_type"], "primary")

    def test_security_types(self):
        from country_data.equity.classify import security_type
        row = lambda sym, iso3, name, industry="": {"symbol": sym, "iso3": iso3, "name": name, "industry": industry}
        self.assertEqual(security_type(row("PETR4.SA", "BRA", "Petrobras")), "Preferred")
        self.assertEqual(security_type(row("TAEE11.SA", "BRA", "Taesa")), "Unit")
        self.assertEqual(security_type(row("HGLG11.SA", "BRA", "CSHG Logistica Fundo de Invest")), "Fund or trust")
        self.assertEqual(security_type(row("005935.KS", "KOR", "Samsung Electronics Pref")), "Preferred")
        self.assertEqual(security_type(row("005930.KS", "KOR", "Samsung Electronics")), "Common")
        self.assertEqual(security_type(row("900948.SS", "CHN", "Inner Mongolia Yitai Coal")), "B share")
        self.assertEqual(security_type(row("SCIN.L", "GBR", "Scottish Investment Trust")), "Fund or trust")
        self.assertEqual(security_type(row("O", "USA", "Realty Income", "REIT - Retail")), "REIT")

    def test_size_buckets(self):
        from country_data.equity.classify import size_bucket
        self.assertEqual([size_bucket(x) for x in [3e11, 5e10, 3e9, 5e8, 1e8, 1e6, None]],
                         ["Mega cap", "Large cap", "Mid cap", "Small cap", "Micro cap", "Nano cap", "Unknown size"])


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


class ThrottleTest(unittest.TestCase):
    def test_empty_full_batch_backs_off_and_retries(self):
        from country_data.equity import prices as equity
        syms = [f"S{i}.L" for i in range(6)]
        universe = pd.DataFrame({"symbol": syms, "iso3": "GBR", "exchange": "LSE", "price_scale": 1.0})
        calls = []

        def download(symbols):  # silent throttle on the first call, data on the second
            calls.append(len(symbols))
            if len(calls) == 1:
                return {}, {}
            return {s: _yahoo_frame(["2026-01-05"], [1.0]) for s in symbols}, {}

        with tempfile.TemporaryDirectory() as d:
            run = equity.fetch_prices(Path(d), universe, ["GBR"], pause=0, backoff_base=0, download=download,
                                      log=lambda m: None)
        self.assertEqual(calls, [6, 6])
        self.assertEqual((run["stored"], run["missing"], run["stopped"]), (6, {}, None))


class WorkersTest(unittest.TestCase):
    def test_partition_balances_and_covers_every_country(self):
        from country_data.equity.prices import partition
        counts = {"CHN": 5278, "HKG": 2561, "KOR": 2645, "CAN": 2641, "TWN": 2301, "AUS": 1730, "ARE": 59}
        groups = partition(counts, 3)
        self.assertEqual(sorted(c for g in groups for c in g), sorted(counts))
        loads = [sum(counts[c] for c in g) for g in groups]
        self.assertLess(max(loads) - min(loads), 2700)


def _price_frame(sym, closes, start="2020-01-01", volume=1000):
    d = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"symbol": sym, "date": d.date, "open": closes, "high": closes, "low": closes,
                         "close": closes, "adj_close": closes, "volume": volume, "available_from": d.date})


class BuildTest(unittest.TestCase):
    def test_glitch_is_flagged_not_edited(self):
        from country_data.equity.summaries import symbol_stats
        real = [100.0] * 300 + [160.0] * 301          # a real jump that holds: counted, not flagged
        st = symbol_stats(_price_frame("X", real), None, 1.0, date(2022, 4, 30))
        self.assertEqual((st["jumps_50"], st["spikes"], st["quality_flag"]), (1, 0, False))
        spike = [100.0] * 300 + [160.0, 101.0] + [101.0] * 299  # a bad tick that reverts: flagged, not edited
        st = symbol_stats(_price_frame("X", spike), None, 1.0, date(2022, 4, 30))
        self.assertEqual((st["spikes"], st["quality_flag"]), (1, True))
        self.assertAlmostEqual(st["last_close"], 101.0)

    def test_aggregates_ignore_market_cap(self):
        from country_data.equity import summaries as equity_build
        with tempfile.TemporaryDirectory() as d:
            mdir = Path(d) / "curated" / "equity" / "monthly"
            mdir.mkdir(parents=True)
            months = pd.to_datetime(["2024-01-31", "2024-02-29"])
            pd.DataFrame({"symbol": ["A", "A", "B", "B"], "month": list(months) * 2,
                          "ret_local": [None, 0.10, None, -0.02], "ret_inr": [None, 0.1, None, -0.02]}).to_parquet(mdir / "GBR.parquet")
            stats = pd.DataFrame({"symbol": ["A", "B"], "quality_flag": [False, False]})
            cls = pd.DataFrame({"symbol": ["A", "B"], "listing_type": "primary", "security_type": "Common",
                                "sector": "Energy", "market_cap_usd": [1e12, 1e6], "status": "Listed",
                                "adjusted": True})
            a = equity_build.country_sector(Path(d), stats, cls)
            b = equity_build.country_sector(Path(d), stats, cls.assign(market_cap_usd=[1e6, 1e12]))
            pd.testing.assert_frame_equal(a, b)
            self.assertAlmostEqual(a.loc[a["sector"] == "Energy", "ew_ret_local"].iat[0], 0.04)

    def test_delisted_count_only_in_the_all_with_delisted_row_and_raw_prices_nowhere(self):
        from country_data.equity import summaries as equity_build
        with tempfile.TemporaryDirectory() as d:
            mdir = Path(d) / "curated" / "equity" / "monthly"
            mdir.mkdir(parents=True)
            months = pd.to_datetime(["2024-01-31", "2024-02-29"])
            pd.DataFrame({"symbol": ["A", "A", "G", "G", "R", "R"], "month": list(months) * 3,
                          "ret_local": [None, 0.10, None, -0.50, None, 5.0],
                          "ret_inr": [None, 0.1, None, -0.5, None, 5.0]}).to_parquet(mdir / "TWN.parquet")
            stats = pd.DataFrame({"symbol": ["A", "G", "R"], "quality_flag": [False, False, False]})
            cls = pd.DataFrame({"symbol": ["A", "G", "R"], "listing_type": "primary", "security_type": "Common",
                                "sector": ["Energy", "Unclassified", "Unclassified"],
                                "status": ["Listed", "Delisted", "Delisted"], "adjusted": [True, True, False]})
            cs = equity_build.country_sector(Path(d), stats, cls).set_index("sector")
            self.assertAlmostEqual(cs.at[equity_build.ALL_WITH_DELISTED, "ew_ret_local"], -0.20)  # A and G, not R
            self.assertAlmostEqual(cs.at[equity_build.ALL_LISTED, "ew_ret_local"], 0.10)
            self.assertNotIn("Unclassified", cs.index)
            # a market with no adjusted delisted company gets no "incl. delisted" row (it would repeat listed)
            listed_only = equity_build.country_sector(Path(d), stats, cls[cls["symbol"] == "A"])
            self.assertNotIn(equity_build.ALL_WITH_DELISTED, set(listed_only["sector"]))

    def test_placeholder_prices_before_listing_are_trimmed(self):
        from country_data.equity.summaries import trim_placeholder, extreme_months
        p = pd.DataFrame({"date": pd.date_range("2007-10-01", periods=5).astype(str),
                          "adj_close": [0.005, 0.005, 66.0, 67.0, 70.0], "volume": [0, 0, 100, 5, 9]})
        self.assertEqual(trim_placeholder(p)["adj_close"].tolist(), [66.0, 67.0, 70.0])
        old = p.assign(adj_close=[60.0, 60.0, 66.0, 67.0, 70.0])  # old data without volume is kept
        self.assertEqual(len(trim_placeholder(old)), 5)
        s = pd.Series([1.0, 1.0, 20.0], index=pd.to_datetime(["2020-01-31", "2020-02-28", "2020-03-31"]))
        self.assertEqual(extreme_months(s), 1)
        self.assertEqual(extreme_months(pd.Series([10.0, 0.5], index=s.index[:2])), 0)  # a collapse is not flagged


class DelistedTest(unittest.TestCase):
    def test_chain_takes_dividends_out_of_the_price_jump(self):
        from country_data.equity.delisted import chain
        # day 2 goes ex-dividend: previous close 10, reference 9 (1.0 paid), close 9.0 = no change in value
        adj = chain([10.0, 9.0, 9.9], [float("nan"), 9.0, 9.0])
        self.assertAlmostEqual(adj[-1], 9.9)
        self.assertAlmostEqual(adj[1] / adj[0], 1.0)
        self.assertAlmostEqual(adj[2] / adj[1], 1.1)

    def test_currencies_and_dates(self):
        from country_data.equity.delisted import chn_currency, _roc, b3_pick
        self.assertEqual([chn_currency(c) for c in ("sh.600001", "sh.900901", "sz.200011")], ["CNY", "USD", "HKD"])
        self.assertEqual(_roc("094/07/05"), "2005-07-05")
        gone = pd.DataFrame({"codneg": ["ABCD3", "ABCD4", "WXYZ4", "WXYZ11"], "days": [10, 500, 50, 300]})
        self.assertEqual(sorted(b3_pick(gone)["codneg"]), ["ABCD3", "WXYZ11"])  # the common line wins when it exists

    def test_incremental_rebuild_only_touches_changed_files(self):
        import os
        from country_data.equity import prices as equity, summaries as equity_build
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for s in ("A.L", "B.L"):
                equity._write(equity.price_path(root, "GBR", s), _price_frame(s, [1.0 + i / 100 for i in range(300)]))
            u = pd.DataFrame({"symbol": ["A.L", "B.L"], "currency": "GBP", "listed": True})
            empty = pd.DataFrame(columns=["symbol", "iso3", "built_from_mtime"])
            job = lambda old: (str(root), "GBR", u, old, {"GBP": 1.3}, date(2021, 3, 1))
            stats, panel = equity_build._country(job(empty))
            self.assertEqual(len(stats), 2)
            stats2, panel2 = equity_build._country(job(stats))
            self.assertIsNone(panel2)  # nothing changed
            _, panel_old = equity_build._country(job(stats.drop(columns="stats_version")))
            self.assertEqual(sorted(panel_old["symbol"].unique()), ["A.L", "B.L"])  # older stats: all recomputed
            p = equity.price_path(root, "GBR", "B.L")
            os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 10))
            stats3, panel3 = equity_build._country(job(stats2))
            self.assertEqual(sorted(panel3["symbol"].unique()), ["A.L", "B.L"])
            changed = stats3[stats3["built_from_mtime"] != stats3["symbol"].map(dict(zip(stats2["symbol"], stats2["built_from_mtime"])))]
            self.assertEqual(changed["symbol"].tolist(), ["B.L"])


class DeadSymbolTest(unittest.TestCase):
    def test_all_dead_batch_is_not_throttling_and_is_skipped_later(self):
        from country_data.equity import prices as equity
        syms = [f"D{i}.PA" for i in range(6)]
        universe = pd.DataFrame({"symbol": syms, "iso3": "FRA", "exchange": "PAR", "price_scale": 1.0})
        calls = []

        def download(symbols):  # Yahoo names a reason for every symbol: not throttling
            calls.append(len(symbols))
            return {}, {s: "Period 'max' is invalid" for s in symbols}

        with tempfile.TemporaryDirectory() as d:
            run = equity.fetch_prices(Path(d), universe, ["FRA"], pause=0, backoff_base=0, download=download,
                                      log=lambda m: None, today=date(2026, 12, 2))
            self.assertIsNone(run["stopped"])
            self.assertEqual(calls, [6, 6])  # first pass + the usual one retry, no backoff loop
            run2 = equity.fetch_prices(Path(d), universe, ["FRA"], pause=0, backoff_base=0, download=download,
                                       log=lambda m: None, today=date(2026, 12, 2))
            self.assertEqual((run2["skipped_dead"], len(calls)), (6, 2))  # same day: not asked again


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


class B3Test(unittest.TestCase):
    def test_parse_fixed_width_cash_rows_only(self):
        from country_data.equity.exchanges import b3_parse

        def rec(date, ticker, tpmerc, close_cents, fatcot, isin):
            line = [" "] * 245
            def put(a, b, v, right=False):
                v = str(v).rjust(b - a + 1, "0") if right else str(v).ljust(b - a + 1)
                line[a - 1:b] = list(v)
            put(1, 2, "01"); put(3, 10, date); put(11, 12, "02"); put(13, 24, ticker); put(25, 27, tpmerc)
            put(28, 39, "PETROBRAS"); put(40, 49, "PN")
            for a, b in ((57, 69), (70, 82), (83, 95), (96, 108), (109, 121)):
                put(a, b, close_cents, right=True)
            put(148, 152, 10, right=True); put(153, 170, 1000, right=True); put(171, 188, 123456, right=True)
            put(211, 217, fatcot, right=True); put(231, 242, isin); put(243, 245, 101, right=True)
            return "".join(line)

        lines = [rec("19930105", "PETR4", "010", 250000, 1000, "BRPETRACNPR6"),   # per 1000 shares, cruzeiro
                 rec("20240102", "PETR4", "010", 3712, 1, "BRPETRACNPR6"),       # per share, real
                 rec("20240102", "PETRA370", "070", 15, 1, "BRPETRACNPR6")]      # an option: dropped
        df = b3_parse(lines)
        self.assertEqual(len(df), 2)
        self.assertAlmostEqual(df["close"].iat[0], 2.5)    # 2500.00 per 1000 shares
        self.assertAlmostEqual(df["close"].iat[1], 37.12)
        self.assertEqual(df["currency_era"].tolist(), ["Cr$ cruzeiro", "R$ real"])
        self.assertAlmostEqual(df["value"].iat[1], 1234.56)


class TwseTest(unittest.TestCase):
    def test_near_actions_vectorised(self):
        from country_data.quality.verify import near_actions
        d = pd.Series(pd.to_datetime(["2024-01-01", "2024-01-05", "2024-01-10"]))
        a = pd.Series(pd.to_datetime(["2024-01-06"]))
        self.assertEqual(near_actions(d, a).tolist(), [False, True, False])
        self.assertEqual(near_actions(d, a.iloc[0:0]).tolist(), [False, False, False])

    def test_twse_parse_cleans_numbers_and_no_trade(self):
        from country_data.equity.exchanges import twse_parse
        j = {"tables": [{"fields": ["證券代號", "證券名稱", "成交股數", "成交筆數", "成交金額", "開盤價", "最高價", "最低價", "收盤價"],
                         "data": [["2330", "台積電", "1,234", "10", "1,000,000", "1,000.00", "1,010.00", "995.00", "1,005.00"],
                                  ["9999", "x", "0", "0", "0", "--", "--", "--", "--"]]}]}
        df = twse_parse(j)
        self.assertEqual(df["close"].iat[0], 1005.0)
        self.assertEqual(df["volume"].iat[0], 1234)
        self.assertTrue(pd.isna(df["close"].iat[1]))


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


class ChatTest(unittest.TestCase):
    """The loop and tool plumbing with a fake model: nothing here calls the API."""

    def _msg(self, stop, *blocks):
        from types import SimpleNamespace as NS
        return NS(stop_reason=stop, content=[NS(**b) for b in blocks])

    def _tools(self):
        from country_data.app import chat

        class Fake(chat.Tools):
            def __init__(self):
                self.specs = {t["name"]: t for t in chat.TOOL_SPECS}
                self.calls = []

            def search_series(self, **kw):
                self.calls.append(kw)
                return {"matches": [{"code": "IND.RATE.POLICY", "last": float("nan")}]}
        return Fake()

    def test_tool_round_then_answer(self):
        from country_data.app.chat import run_turn
        tools = self._tools()
        replies = iter([self._msg("tool_use", {"type": "tool_use", "id": "t1", "name": "search_series",
                                               "input": {"query": "policy rate", "country": "IND"}}),
                        self._msg("end_turn", {"type": "text", "text": "IND.RATE.POLICY"})])

        def step(messages):
            yield {"type": "text", "text": "..."}
            yield {"type": "_final", "message": next(replies)}
        messages = [{"role": "user", "content": "India policy rate?"}]
        events = list(run_turn(messages, tools, step))
        self.assertEqual(tools.calls, [{"query": "policy rate", "country": "IND"}])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user", "assistant"])
        result = messages[2]["content"][0]
        self.assertEqual(result["tool_use_id"], "t1")
        self.assertIn('"last":null', result["content"])  # NaN made JSON-safe
        self.assertEqual(events[-1]["type"], "done")

    def test_bad_input_is_an_error_result_and_truncated_calls_never_run(self):
        from country_data.app.chat import run_turn
        tools = self._tools()
        bad = self._msg("tool_use", {"type": "tool_use", "id": "t1", "name": "search_series", "input": {"query": 5}})
        replies = iter([bad, self._msg("end_turn", {"type": "text", "text": "ok"})])
        messages = [{"role": "user", "content": "q"}]
        list(run_turn(messages, tools, lambda m: iter([{"type": "_final", "message": next(replies)}])))
        self.assertTrue(messages[2]["content"][0]["is_error"])
        self.assertEqual(tools.calls, [])
        cut = self._msg("max_tokens", {"type": "tool_use", "id": "t2", "name": "search_series", "input": {"query": "x"}})
        messages = [{"role": "user", "content": "q"}]
        events = list(run_turn(messages, tools, lambda m: iter([{"type": "_final", "message": cut}])))
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(tools.calls, [])
        self.assertEqual(len(messages), 1)  # the cut-off turn is not kept

    def test_validate_and_no_key(self):
        from country_data.app import chat
        spec = {t["name"]: t for t in chat.TOOL_SPECS}["screen_companies"]["input_schema"]
        self.assertIsNone(chat.validate(spec, {"ranges": {"ret_1y": [0.1, None]}, "limit": 10}))
        self.assertIn("<= 50", chat.validate(spec, {"limit": 500}))
        self.assertIn("not a known field", chat.validate(spec, {"filters": {"country": ["JPN"]}}))
        with mock.patch.object(chat, "api_key", return_value=None):
            events = list(chat.chat(chat.Sessions(), self._tools(), None, "hi"))
        self.assertEqual(events[0]["code"], "no_key")


class CharacteristicsTest(unittest.TestCase):
    def test_spread_estimators_recover_a_known_spread(self):
        import numpy as np
        from country_data.equity.characteristics import corwin_schultz, abdi_ranaldo
        rng = np.random.default_rng(1)
        spread, days, steps = 0.02, 2000, 390
        mid = 100 * np.exp(np.cumsum(rng.normal(0, 0.01 / np.sqrt(steps), days * steps)))
        trade = mid * (1 + spread / 2 * rng.choice([-1, 1], size=mid.size))  # bid-ask bounce
        t = trade.reshape(days, steps)
        h, l, c = t.max(1), t.min(1), t[:, -1]
        self.assertAlmostEqual(abdi_ranaldo(h, l, c), spread, delta=0.004)
        self.assertAlmostEqual(corwin_schultz(h, l, c), spread, delta=0.008)

    def test_momentum_skips_the_last_month_and_beta_is_recovered(self):
        import numpy as np
        from country_data.equity.characteristics import symbol_chars, add_betas
        days = pd.bdate_range("2015-01-01", "2019-12-31")
        adj = pd.Series(np.linspace(1, 2, len(days)), index=days)
        p = pd.DataFrame({"date": days.date.astype(str), "open": adj.values, "high": adj.values * 1.01,
                          "low": adj.values * 0.99, "close": adj.values, "adj_close": adj.values, "volume": 1000.0})
        c = symbol_chars(p, 1.0).set_index("month")
        m = adj.groupby(adj.index.to_period("M")).last()
        dec18 = pd.Timestamp("2018-12-31")
        # end of t-1 (Nov 2018) over end of t-12 (Dec 2017): the eleven months before the skipped month
        self.assertAlmostEqual(c.at[dec18, "mom_12_1"], m[pd.Period("2018-11")] / m[pd.Period("2017-12")] - 1)
        # beta: a stock whose monthly return is exactly 2x the market's
        months = pd.date_range("2015-01-31", periods=48, freq="ME")
        mkt = pd.Series(np.random.default_rng(2).normal(0, 0.05, 48), index=months)
        panel = pd.DataFrame({"symbol": "X", "month": months, "ret_1m": 2 * mkt.values})
        b = add_betas(panel, mkt)
        self.assertAlmostEqual(b["beta_36m"].iloc[-1], 2.0, places=6)
        self.assertTrue(np.isnan(b["beta_36m"].iloc[10]))  # fewer than 24 months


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


class TestNonSessionRows(unittest.TestCase):
    def test_rules(self):
        import pandas as pd
        from country_data.equity.prices import drop_non_sessions
        d = pd.DataFrame({"date": ["2010-07-29", "2010-07-30", "2026-02-05", "2026-02-06", "2011-03-05", "2015-03-08"],
                          "close": [1.0, 0.001, 1.0, 1.0, 1.0, 1.0]})  # Thu, Fri, Thu, Fri, Sat, Sun
        isr = drop_non_sessions(d, "ISR")["date"].tolist()
        self.assertEqual(isr, ["2010-07-29", "2026-02-05", "2026-02-06"])  # pre-2026 Friday and weekend rows go
        self.assertEqual(drop_non_sessions(d, "USA")["date"].tolist(), d["date"].tolist()[:4])  # weekend rows go
        self.assertEqual(len(drop_non_sessions(d, "ARE")), len(d))  # Sunday-Thursday markets untouched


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
