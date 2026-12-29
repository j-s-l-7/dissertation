"""Company prices and tables (country_data/equity): Yahoo universe and prices, throttling, classification, summaries, delisted companies, exchange files, characteristics.

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd


def _yahoo_frame(days, close, div=None):
    idx = pd.DatetimeIndex(pd.to_datetime(days)).tz_localize("Europe/London")
    n = len(days)
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Adj Close": close,
                         "Volume": [1000] * n, "Dividends": div or [0.0] * n, "Stock Splits": [0.0] * n}, index=idx)


def _price_frame(sym, closes, start="2020-01-01", volume=1000):
    d = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"symbol": sym, "date": d.date, "open": closes, "high": closes, "low": closes,
                         "close": closes, "adj_close": closes, "volume": volume, "available_from": d.date})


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

    def test_connection_failures_are_asked_for_again(self):
        """'NoneType' is no answer: a batch where every symbol fails so backs off, and a rerun asks for the rest again."""
        from country_data.equity import prices as equity
        universe = pd.DataFrame({"symbol": ["A.L", "B.L"], "iso3": "GBR", "exchange": "LSE", "price_scale": 1.0})
        calls = []

        def download(symbols):
            calls.append(list(symbols))
            return {s: _yahoo_frame(["2026-01-05"], [100.0]) for s in symbols if s == "A.L" or len(calls) > 2}, \
                {s: "TypeError(\"'NoneType' object is not subscriptable\")" for s in symbols if s == "B.L" and len(calls) <= 2}
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                run = equity.fetch_prices(Path(d), universe, ["GBR"], pause=0, download=download, log=lambda m: None)
            self.assertEqual(calls, [["A.L", "B.L"], ["B.L"], ["B.L"]])
            self.assertEqual((run["stored"], run["skipped_dead"]), (1, 0))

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


    def test_a_day_still_trading_is_not_stored(self):
        from datetime import datetime, timezone
        from country_data.equity import prices as equity
        universe = pd.DataFrame({"symbol": ["A.L"], "iso3": "GBR", "exchange": "LSE", "price_scale": 1.0,
                                 "timezone": "Europe/London"})
        frame = _yahoo_frame(["2026-01-05", "2026-01-06"], [100.0, 101.0], div=[0.0, 1.0])
        for hour, days, dividends in ((12, 1, 0), (19, 2, 1)):
            with tempfile.TemporaryDirectory() as d:
                equity.fetch_prices(Path(d), universe, ["GBR"], pause=0, download=lambda s: ({"A.L": frame}, {}),
                                    log=lambda m: None, clock=lambda: datetime(2026, 1, 6, hour, tzinfo=timezone.utc))
                self.assertEqual(len(pd.read_parquet(equity.price_path(Path(d), "GBR", "A.L"))), days)
                self.assertEqual(len(pd.read_parquet(equity.action_path(Path(d), "GBR", "A.L"))), dividends)

    def test_a_much_shorter_answer_never_replaces_the_stored_history(self):
        from country_data.equity import prices as equity
        universe = pd.DataFrame({"symbol": ["A.L"], "iso3": "GBR", "exchange": "LSE", "price_scale": 1.0})
        days = [str(x.date()) for x in pd.bdate_range("2025-01-01", periods=30)]
        with tempfile.TemporaryDirectory() as d:
            def fetch(keep):
                return equity.fetch_prices(Path(d), universe, ["GBR"], pause=0, force=True, log=lambda m: None,
                                           download=lambda s: ({"A.L": _yahoo_frame(keep, [100.0] * len(keep))}, {}))
            stored = lambda: len(pd.read_parquet(equity.price_path(Path(d), "GBR", "A.L")))
            fetch(days)
            run = fetch(days[-1:])
            self.assertEqual((stored(), run["stored"]), (30, 0))
            self.assertIn("kept the stored 30 days", run["missing"]["A.L"])
            self.assertEqual(fetch(days[2:])["stored"], 1)  # Yahoo dropping a day or two is normal
            self.assertEqual(stored(), 28)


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

    def test_lima_reference_is_used_only_where_it_can_be_right(self):
        import numpy as np
        from country_data.equity.exchange_eod import bvl_reference
        dates = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-03-20", "2026-03-23", "2026-05-05", "2026-05-06"]
        close = [100.0, 98.0, 99.0, 98.0, 120.0, 12.0, 12.5, 12.4]
        ref = [np.nan, 97.0, 99.5, 98.5, 0.0, 12.0, 14.0, 12.3]
        got = bvl_reference(pd.Series(dates), close, ref)
        self.assertTrue(np.isnan(got[0]))
        self.assertEqual(got[1:].tolist(), [97.0,          # a dividend: the exchange's lower reference
                                            98.0,          # raised a little: not a dividend, last close used
                                            98.5,          # a small dividend
                                            98.0,          # none after ten idle weeks: last close, so the move is kept
                                            12.0,          # a 10-for-1 split
                                            12.0, 12.5])   # after 27 Apr 2026 small changes are not trusted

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


if __name__ == "__main__":
    unittest.main()


class IndiaAdjustmentTest(unittest.TestCase):
    def test_lake_bonus_applied_only_where_the_price_moved(self):
        from country_data.equity.india_history import confirm_events
        d = pd.bdate_range("2009-11-20", periods=8)
        # a 1:1 bonus on the 5th day (close halves), NSE's previous close not adjusted (factor 1 everywhere)
        h = pd.DataFrame({"date": d, "close": [2100, 2190, 2180, 2195, 1064, 1046, 1063, 1098], "factor": 1.0})
        ev = pd.DataFrame({"ex_date": [pd.Timestamp("2009-11-26")], "factor": [0.5]})
        out, n = confirm_events(h, ev)
        self.assertEqual(n, 1)
        self.assertEqual(out.loc[out["factor"] != 1, "date"].tolist(), [d[4]])
        # the same event is not applied twice when NSE already caught it
        _, n2 = confirm_events(out, ev)
        self.assertEqual(n2, 0)
        # a recorded bonus with no matching move (a 10% fall) changes nothing
        flat = h.assign(close=[2100, 2190, 2180, 2195, 1975, 1980, 1990, 2000])
        _, n3 = confirm_events(flat, ev)
        self.assertEqual(n3, 0)

    def test_dividends_and_splits_from_lake_factors(self):
        from country_data.equity.india_lake import corporate_actions
        px = pd.DataFrame({"date": pd.to_datetime(["2025-08-12", "2025-08-13", "2025-08-14", "2025-10-28"]),
                           "close": [1380.0, 1382.5, 1378.0, 700.0]})
        fac = pd.DataFrame({"ex_date": ["2025-08-14", "2025-10-28"], "factor": [0.996022, 0.5],
                            "kind": ["dividend", "bonus"]})
        a = corporate_actions(px, fac)
        self.assertEqual(a["date"].tolist(), ["2025-08-14", "2025-10-28"])
        self.assertAlmostEqual(a["dividend"].iat[0], (1 - 0.996022) * 1382.5, places=6)  # close before the ex-date
        self.assertEqual(a["split"].tolist(), [0.0, 2.0])
        self.assertTrue(corporate_actions(px, fac.iloc[0:0]).empty)
