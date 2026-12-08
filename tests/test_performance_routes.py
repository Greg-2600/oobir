"""Offline performance regression tests for the heaviest read routes.

These tests guard the algorithmic cost of the batch export and screener
routes rather than wall-clock latency, so they stay deterministic on slow or
shared CI runners. They assert that each route makes a bounded number of
provider or database calls per requested item and that repeated screener
requests reuse the cache instead of re-querying the upstream provider.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api


def _quote(symbol: str, **overrides) -> dict:
    """Build a minimal screener quote for the given symbol."""
    quote = {
        "symbol": symbol,
        "shortName": f"{symbol} Inc.",
        "longName": f"{symbol} Incorporated",
        "regularMarketPrice": 100.0,
        "regularMarketChange": 1.5,
        "regularMarketChangePercent": 1.5,
        "regularMarketVolume": 1_000_000,
        "averageDailyVolume3Month": 900_000,
        "marketCap": 10_000_000_000,
        "exchange": "NMS",
        "quoteType": "EQUITY",
    }
    quote.update(overrides)
    return quote


class TestBatchRoutePerformance(unittest.TestCase):
    """Batch routes should call the payload helper once per symbol."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("flow_api.get_fundamentals_payload")
    def test_batch_fundamentals_calls_payload_once_per_symbol(self, mock_payload):
        mock_payload.side_effect = lambda symbol: {"symbol": symbol}

        symbols = [f"SYM{i}" for i in range(50)]
        response = self.client.post("/api/batch/fundamentals", json=symbols)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_payload.call_count, len(symbols))
        self.assertEqual(set(response.json()), set(symbols))

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_batch_price_history_uses_one_database_query(
        self, _mock_get, mock_conn, mock_bulk, _mock_set
    ):
        symbols = [f"SYM{i}" for i in range(50)]
        rows = [{"Date": "2024-01-01", "Close": 10.0}]
        mock_bulk.return_value = {symbol: rows for symbol in symbols}

        response = self.client.post("/api/batch/price-history", json=symbols)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_conn.call_count, 1)
        mock_bulk.assert_called_once_with(
            mock_conn.return_value,
            symbols,
            limit=flow_api.PRICE_HISTORY_WINDOW,
        )
        self.assertEqual(set(response.json()), set(symbols))

    @patch("flow_api.get_fundamentals_payload")
    def test_batch_fundamentals_scales_linearly_with_symbol_count(self, mock_payload):
        mock_payload.side_effect = lambda symbol: {"symbol": symbol}

        small = [f"S{i}" for i in range(10)]
        large = [f"L{i}" for i in range(40)]

        self.client.post("/api/batch/fundamentals", json=small)
        small_calls = mock_payload.call_count

        self.client.post("/api/batch/fundamentals", json=large)
        large_calls = mock_payload.call_count - small_calls

        self.assertEqual(small_calls, len(small))
        self.assertEqual(large_calls, len(large))
        self.assertEqual(large_calls, 4 * small_calls)

    @patch("flow_api.get_fundamentals_payload")
    def test_batch_isolates_symbol_errors_without_retries(self, mock_payload):
        def payload(symbol):
            if symbol == "BAD":
                raise ValueError("provider failed")
            return {"symbol": symbol}

        mock_payload.side_effect = payload

        response = self.client.post(
            "/api/batch/fundamentals", json=["GOOD", "BAD", "ALSO"]
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_payload.call_count, 3)
        self.assertIn("error", response.json()["BAD"])


class TestScreenerRoutePerformance(unittest.TestCase):
    """Screener routes should keep provider work bounded and cache results."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("flow_api.flow.ensure_ollama")
    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.db.get_cached_data", return_value=None)
    @patch("flow.yf.Ticker")
    @patch("flow.yf.screener.screen")
    def test_money_flow_day_uses_one_screen_call(
        self, mock_screen, mock_ticker, mock_get, mock_set, _mock_ollama
    ):
        mock_screen.return_value = {"quotes": [_quote(f"D{i}") for i in range(25)]}

        response = self.client.get("/api/screener/money-flow?period=day&limit=25")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 25)
        mock_screen.assert_called_once()
        mock_ticker.assert_not_called()
        mock_set.assert_called_once()

    @patch("flow_api.flow.ensure_ollama")
    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.db.get_cached_data", return_value=None)
    @patch("flow.yf.Ticker")
    @patch("flow.yf.screener.screen")
    def test_money_flow_period_fetches_each_active_ticker_once(
        self, mock_screen, mock_ticker, mock_get, mock_set, _mock_ollama
    ):
        quotes = [_quote(f"P{i}") for i in range(100)]
        mock_screen.return_value = {"quotes": quotes}
        history = pd.DataFrame(
            {"Close": [100.0, 101.0, 102.0], "Volume": [1_000, 2_000, 3_000]}
        )
        created = []

        def make_ticker(_symbol):
            ticker = MagicMock()
            ticker.history.return_value = history
            created.append(ticker)
            return ticker

        mock_ticker.side_effect = make_ticker

        response = self.client.get("/api/screener/money-flow?period=month&limit=10")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 10)
        self.assertEqual(len(created), 100)
        self.assertTrue(all(t.history.call_count == 1 for t in created))
        self.assertTrue(
            all(row["regularMarketPrice"] == 100.0 for row in response.json())
        )
        mock_screen.assert_called_once()

    @patch("flow.yf.Ticker")
    @patch("flow.yf.screener.screen")
    def test_money_flow_non_day_reuses_rows_across_limits_and_directions(
        self, mock_screen, mock_ticker
    ):
        moves = {"AAA": 1.1, "BBB": 1.2, "CCC": 1.3}
        quotes = [
            _quote(symbol, regularMarketPrice=100.0 * moves[symbol])
            for symbol in ("AAA", "BBB", "CCC")
        ]
        mock_screen.return_value = {"quotes": quotes}

        created = []

        def make_ticker(symbol):
            ticker = MagicMock()
            ticker.history.return_value = pd.DataFrame(
                {
                    "Close": [100.0, 100.0 * moves[symbol]],
                    "Volume": [1_000, 1_000],
                }
            )
            created.append(ticker)
            return ticker

        mock_ticker.side_effect = make_ticker
        store = {}

        def get_cached(endpoint, key):
            return store.get((endpoint, key))

        def set_cached(endpoint, data, key):
            store[(endpoint, key)] = data

        with (
            patch("flow_api.db.get_cached_data", side_effect=get_cached),
            patch("flow_api.db.set_cached_data", side_effect=set_cached),
        ):
            first = self.client.get(
                "/api/screener/money-flow?period=month&direction=in&limit=1"
            )
            second = self.client.get(
                "/api/screener/money-flow?period=month&direction=in&limit=3"
            )
            third = self.client.get(
                "/api/screener/money-flow?period=month&direction=out&limit=2"
            )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(third.status_code, 200)
        self.assertEqual([row["symbol"] for row in first.json()], ["CCC"])
        self.assertEqual(
            [row["symbol"] for row in second.json()], ["CCC", "BBB", "AAA"]
        )
        self.assertEqual([row["symbol"] for row in third.json()], ["AAA", "BBB"])

        # One snapshot and one history fetch per ticker serves every limit and
        # both directions for the same period.
        mock_screen.assert_called_once_with("most_actives", count=100)
        self.assertEqual(len(created), 3)
        self.assertTrue(all(ticker.history.call_count == 1 for ticker in created))
        self.assertIn(("money-flow", "month"), store)

    @patch("flow_api.flow.ensure_ollama")
    @patch("flow.yf.screener.screen")
    def test_money_flow_repeated_request_is_served_from_cache(
        self, mock_screen, _mock_ollama
    ):
        mock_screen.return_value = {"quotes": [_quote(f"C{i}") for i in range(25)]}
        store = {}

        def get_cached(endpoint, key):
            return store.get((endpoint, key))

        def set_cached(endpoint, data, key):
            store[(endpoint, key)] = data

        with (
            patch("flow_api.db.get_cached_data", side_effect=get_cached),
            patch("flow_api.db.set_cached_data", side_effect=set_cached),
        ):
            first = self.client.get("/api/screener/money-flow?period=day&limit=25")
            second = self.client.get("/api/screener/money-flow?period=day&limit=25")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        mock_screen.assert_called_once()

    @patch("flow_api.db_timescale.get_conn")
    def test_fundamental_screener_issues_single_query(self, mock_get_conn):
        cursor = MagicMock()
        cursor.fetchall.return_value = [
            {"ticker": "AAPL", "market_cap": 3_000_000_000_000},
            {"ticker": "MSFT", "market_cap": 2_800_000_000_000},
        ]
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cursor
        conn.cursor.return_value.__exit__.return_value = False
        mock_get_conn.return_value = conn

        response = self.client.get("/api/fundamentals-db?limit=2")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 2)
        cursor.execute.assert_called_once()
        conn.close.assert_called_once()


class TestExportRoutePerformance(unittest.TestCase):
    """Single-symbol export routes should fetch the payload exactly once."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("flow_api.get_fundamentals_payload")
    def test_export_fundamentals_fetches_payload_once(self, mock_payload):
        mock_payload.return_value = {"symbol": "AAPL", "pe_ratio": 25.5}

        response = self.client.get("/api/export/fundamentals/AAPL?format=csv")

        self.assertEqual(response.status_code, 200)
        mock_payload.assert_called_once_with("AAPL")

    @patch("flow_api.get_price_history_payload")
    def test_export_price_history_fetches_payload_once(self, mock_payload):
        mock_payload.return_value = {"symbol": "AAPL", "data": []}

        response = self.client.get("/api/export/price-history/AAPL?format=csv")

        self.assertEqual(response.status_code, 200)
        mock_payload.assert_called_once_with("AAPL")


if __name__ == "__main__":
    unittest.main()
