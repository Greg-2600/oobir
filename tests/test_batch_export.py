"""Tests for batch endpoints and data export functionality."""

import csv
import io
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api


class TestBatchEndpoints(unittest.TestCase):
    """Test cases for batch endpoints."""

    def setUp(self):
        """Set up test client."""
        self.client = TestClient(flow_api.app)
        self.api_key = "test-api-key-12345"

    @patch("flow_api.get_fundamentals_payload")
    def test_batch_fundamentals(self, mock_payload):
        """Test batch fundamentals endpoint."""
        mock_payload.side_effect = lambda s: {"symbol": s, "pe_ratio": 25.5}

        response = self.client.post(
            "/api/batch/fundamentals",
            json=["AAPL", "GOOGL"],
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("AAPL", data)
        self.assertIn("GOOGL", data)

    @patch("flow_api.get_fundamentals_payload")
    def test_batch_fundamentals_get_query(self, mock_payload):
        """GET batch fundamentals is the read-only form used by browser pages."""
        mock_payload.side_effect = lambda s: {"symbol": s, "pe_ratio": 25.5}

        response = self.client.get(
            "/api/batch/fundamentals?symbols=AAPL,GOOGL",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"AAPL", "GOOGL"})
        self.assertEqual(mock_payload.call_args_list[0].args[0], "AAPL")
        self.assertEqual(mock_payload.call_args_list[1].args[0], "GOOGL")

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_batch_price_history(self, _mock_get, mock_conn, mock_bulk, _mock_set):
        """Test batch price history endpoint."""
        rows = [
            {
                "Date": "2024-01-01T00:00:00+00:00",
                "Open": 150.0,
                "High": 151.0,
                "Low": 149.0,
                "Close": 150.5,
                "Volume": 1000,
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            }
        ]
        mock_bulk.return_value = {"AAPL": rows, "MSFT": rows}

        response = self.client.post(
            "/api/batch/price-history",
            json=["AAPL", "MSFT"],
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["AAPL"], {"data": rows})
        self.assertEqual(data["MSFT"], {"data": rows})
        self.assertEqual(mock_conn.call_count, 1)


class TestBatchFundamentalsLookup(unittest.TestCase):
    """Cold batch requests should use one database query, not one per ticker."""

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.get_fundamentals_payload")
    @patch("flow_api.db_timescale.fetch_latest_fundamentals_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_uses_one_bulk_query_for_cold_symbols(
        self, _mock_get, mock_conn, mock_bulk, mock_single, mock_set
    ):
        symbols = [f"SYM{index}" for index in range(50)]
        mock_bulk.return_value = {
            symbol: {
                "ticker": symbol,
                "raw_info": {"currentPrice": 10.0, "trailingPE": 5.0},
            }
            for symbol in symbols
        }

        response = flow_api._batch_fundamentals_response(symbols)
        data = json.loads(response.body)

        self.assertEqual(mock_conn.call_count, 1)
        mock_bulk.assert_called_once()
        self.assertEqual(mock_bulk.call_args.args[1], symbols)
        mock_single.assert_not_called()
        self.assertEqual(set(data), set(symbols))
        self.assertEqual(data["SYM0"]["symbol"], "SYM0")
        self.assertEqual(data["SYM0"]["pe_ratio"], 5.0)
        self.assertEqual(mock_set.call_count, len(symbols))

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.db_timescale.fetch_latest_fundamentals_bulk")
    @patch("flow_api.db_timescale.fetch_latest_fundamentals")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_bulk_payload_matches_single_symbol_path(
        self, _mock_get, _mock_conn, mock_single_fetch, mock_bulk, _mock_set
    ):
        rows = {
            "AAPL": {
                "ticker": "AAPL",
                "fetched_at": "2026-12-05T21:00:00+00:00",
                "raw_info": {"currentPrice": 100.0, "trailingPE": 20.0},
            },
            "MSFT": {
                "ticker": "MSFT",
                "currentPrice": 200.0,
                "previousClose": 199.0,
            },
        }
        symbols = ["AAPL", "MSFT"]
        mock_single_fetch.side_effect = lambda _conn, symbol: rows[symbol]
        mock_bulk.return_value = rows

        expected = {
            symbol: flow_api.get_fundamentals_payload(symbol) for symbol in symbols
        }
        response = flow_api._batch_fundamentals_response(symbols)

        self.assertEqual(json.loads(response.body), expected)

    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data")
    def test_warm_cache_skips_database(self, mock_get, mock_conn):
        mock_get.side_effect = lambda _endpoint, symbol: {"symbol": symbol}

        response = flow_api._batch_fundamentals_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(data, {"AAPL": {"symbol": "AAPL"}, "MSFT": {"symbol": "MSFT"}})
        mock_conn.assert_not_called()

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.get_fundamentals_payload", return_value={"symbol": "MSFT"})
    @patch("flow_api.db_timescale.fetch_latest_fundamentals_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_missing_bulk_row_falls_back_to_single_symbol(
        self, _mock_get, _mock_conn, mock_bulk, mock_single, _mock_set
    ):
        mock_bulk.return_value = {
            "AAPL": {"ticker": "AAPL", "currentPrice": 100.0},
        }

        response = flow_api._batch_fundamentals_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(data["AAPL"]["symbol"], "AAPL")
        self.assertEqual(data["MSFT"], {"symbol": "MSFT"})
        mock_single.assert_called_once_with("MSFT")

    @patch("flow_api.get_fundamentals_payload")
    @patch("flow_api.db_timescale.fetch_latest_fundamentals_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_bulk_failure_falls_back_per_symbol(
        self, _mock_get, _mock_conn, mock_bulk, mock_single
    ):
        mock_bulk.side_effect = RuntimeError("database down")
        mock_single.side_effect = lambda symbol: {"symbol": symbol}

        response = flow_api._batch_fundamentals_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(data, {"AAPL": {"symbol": "AAPL"}, "MSFT": {"symbol": "MSFT"}})
        self.assertEqual(mock_single.call_count, 2)

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api.get_fundamentals_payload")
    @patch("flow_api._fundamentals_payload_from_db_row")
    @patch("flow_api.db_timescale.fetch_latest_fundamentals_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_bad_bulk_row_is_isolated_per_symbol(
        self,
        _mock_get,
        _mock_conn,
        mock_bulk,
        mock_convert,
        mock_single,
        mock_set,
    ):
        mock_bulk.return_value = {
            "AAPL": {"ticker": "AAPL"},
            "BAD": {"ticker": "BAD"},
        }

        def convert(row, symbol):
            if symbol == "BAD":
                raise ValueError("corrupt row")
            return {"symbol": symbol}

        mock_convert.side_effect = convert

        response = flow_api._batch_fundamentals_response(["AAPL", "BAD"])
        data = json.loads(response.body)

        self.assertEqual(data["AAPL"], {"symbol": "AAPL"})
        self.assertIn("error", data["BAD"])
        self.assertNotIn("corrupt row", json.dumps(data))
        mock_single.assert_not_called()
        mock_set.assert_called_once_with("fundamentals", {"symbol": "AAPL"}, "AAPL")


class TestBatchPriceHistoryLookup(unittest.TestCase):
    """Cold batch requests should use one database query, not one per ticker."""

    @staticmethod
    def _rows(close=10.0):
        return [
            {
                "Date": "2024-01-01T00:00:00+00:00",
                "Open": close,
                "High": close + 1,
                "Low": close - 1,
                "Close": close,
                "Volume": 1000,
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            }
        ]

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api._price_history_from_provider")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_uses_one_bulk_query_for_cold_symbols(
        self, _mock_get, mock_conn, mock_bulk, mock_provider, mock_set
    ):
        symbols = [f"SYM{index}" for index in range(50)]
        rows = self._rows()
        mock_bulk.return_value = {symbol: rows for symbol in symbols}

        response = flow_api._batch_price_history_response(symbols)
        data = json.loads(response.body)

        self.assertEqual(mock_conn.call_count, 1)
        mock_bulk.assert_called_once_with(
            mock_conn.return_value, symbols, limit=flow_api.PRICE_HISTORY_WINDOW
        )
        mock_provider.assert_not_called()
        self.assertEqual(set(data), set(symbols))
        self.assertEqual(data["SYM0"], {"data": rows})
        self.assertEqual(mock_set.call_count, len(symbols))

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api._price_history_from_provider")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data")
    def test_warm_cache_skips_database(
        self, mock_get, mock_conn, _mock_bulk, _mock_provider, _mock_set
    ):
        rows = self._rows()
        mock_get.side_effect = lambda _endpoint, _symbol: {"data": rows}

        response = flow_api._batch_price_history_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(data, {"AAPL": {"data": rows}, "MSFT": {"data": rows}})
        mock_conn.assert_not_called()

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api._price_history_from_provider")
    @patch("flow_api.db_timescale.fetch_price_history")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_missing_bulk_row_uses_provider_without_another_db_query(
        self,
        _mock_get,
        mock_conn,
        mock_bulk,
        _mock_single_fetch,
        mock_provider,
        _mock_set,
    ):
        rows = self._rows()
        mock_bulk.return_value = {"AAPL": rows}
        mock_provider.return_value = {"data": rows}

        response = flow_api._batch_price_history_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(mock_conn.call_count, 1)
        mock_provider.assert_called_once_with("MSFT")
        mock_bulk.assert_called_once()
        self.assertEqual(data["AAPL"], {"data": rows})
        self.assertEqual(data["MSFT"], {"data": rows})

    @patch("flow_api.get_price_history_payload")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_bulk_failure_falls_back_per_symbol(
        self, _mock_get, _mock_conn, mock_bulk, mock_single
    ):
        mock_bulk.side_effect = RuntimeError("database down")
        mock_single.side_effect = lambda symbol: {"symbol": symbol, "data": []}

        response = flow_api._batch_price_history_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(data["AAPL"]["symbol"], "AAPL")
        self.assertEqual(data["MSFT"]["symbol"], "MSFT")
        self.assertEqual(mock_single.call_count, 2)

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api._price_history_from_provider")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_oversized_cached_payload_is_trimmed(
        self, mock_get, _mock_conn, mock_bulk, _mock_provider, mock_set
    ):
        cached = {
            "data": [
                {"Close": float(index)}
                for index in range(flow_api.PRICE_HISTORY_WINDOW + 5)
            ]
        }
        mock_get.side_effect = lambda _endpoint, symbol: (
            cached if symbol == "AAPL" else None
        )
        mock_bulk.return_value = {"MSFT": self._rows()}

        response = flow_api._batch_price_history_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(len(data["AAPL"]["data"]), flow_api.PRICE_HISTORY_WINDOW)
        mock_set.assert_any_call("price-history", data["AAPL"], "AAPL")

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api._price_history_from_provider")
    @patch("flow_api.db_timescale.fetch_price_history")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_empty_bulk_rows_fall_back_to_provider(
        self,
        _mock_get,
        mock_conn,
        mock_bulk,
        mock_single_fetch,
        mock_provider,
        mock_set,
    ):
        """An empty row list counts as missing, not as an empty history."""
        rows = self._rows()
        mock_bulk.return_value = {"AAPL": rows, "MSFT": []}
        mock_provider.return_value = {"data": rows}

        response = flow_api._batch_price_history_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(mock_conn.call_count, 1)
        mock_provider.assert_called_once_with("MSFT")
        # The bulk query succeeded, so no per-symbol database retry runs and
        # only the symbol served from the bulk rows is written back to cache.
        mock_single_fetch.assert_not_called()
        self.assertEqual(mock_set.call_count, 1)
        self.assertEqual(mock_set.call_args.args[0], "price-history")
        self.assertEqual(mock_set.call_args.args[2], "AAPL")
        self.assertEqual(data["AAPL"], {"data": rows})
        self.assertEqual(data["MSFT"], {"data": rows})

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api._price_history_from_provider")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_partial_bulk_rows_pass_through_without_provider(
        self, _mock_get, _mock_conn, mock_bulk, mock_provider, _mock_set
    ):
        """Rows missing columns are returned as stored, without a provider call."""
        mock_bulk.return_value = {"AAPL": [{"Close": 1.0}]}

        response = flow_api._batch_price_history_response(["AAPL"])
        data = json.loads(response.body)

        self.assertEqual(data["AAPL"], {"data": [{"Close": 1.0}]})
        mock_provider.assert_not_called()

    @patch("flow_api.db.set_cached_data")
    @patch("flow_api._price_history_from_provider")
    @patch("flow_api.db_timescale.fetch_price_history_bulk")
    @patch("flow_api.db_timescale.get_conn")
    @patch("flow_api.db.get_cached_data", return_value=None)
    def test_provider_failure_in_batch_is_isolated_per_symbol(
        self, _mock_get, _mock_conn, mock_bulk, mock_provider, _mock_set
    ):
        """One symbol's provider failure must not sink the whole batch."""
        rows = self._rows()
        mock_bulk.return_value = {"AAPL": rows}
        mock_provider.side_effect = RuntimeError("boom")

        response = flow_api._batch_price_history_response(["AAPL", "MSFT"])
        data = json.loads(response.body)

        self.assertEqual(data["AAPL"], {"data": rows})
        self.assertEqual(set(data["MSFT"]), {"error", "detail"})
        self.assertNotIn("boom", response.body.decode())


class TestBatchPredictLookup(unittest.TestCase):
    """Cold batch predictions should warm histories with one database query."""

    @staticmethod
    def _rows():
        return [
            {
                "Date": f"2026-01-{day:02d}",
                "Open": 100.0 + day,
                "High": 101.0 + day,
                "Low": 99.0 + day,
                "Close": 100.0 + day * 0.1,
                "Volume": 100000,
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            }
            for day in range(1, 121)
        ]

    def setUp(self):
        self.client = TestClient(flow_api.app)
        self.api_key = "test-api-key-12345"

    def test_cold_batch_uses_one_bulk_query(self):
        symbols = [f"SYM{index}" for index in range(50)]
        rows = self._rows()
        cache = {}
        connections = []
        single_queries = []

        def get_conn(*_args, **_kwargs):
            connections.append(1)
            return MagicMock()

        def bulk(_conn, tickers, limit=None):
            self.assertEqual(limit, flow_api.ML_HISTORY_LIMIT)
            return {ticker: rows for ticker in tickers}

        def single(_conn, ticker, limit=None, since_days=None):
            single_queries.append(ticker)
            return rows

        def cache_get(endpoint, key):
            return cache.get((endpoint, key))

        def cache_set(endpoint, payload, key, market_aware=True):
            cache[(endpoint, key)] = payload
            return True

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db_timescale.get_conn", side_effect=get_conn),
            patch(
                "flow_api.db_timescale.fetch_price_history_bulk", side_effect=bulk
            ) as bulk_mock,
            patch("flow_api.db_timescale.fetch_price_history", side_effect=single),
            patch("flow_api.db.get_cached_data", side_effect=cache_get),
            patch("flow_api.db.set_cached_data", side_effect=cache_set),
            patch(
                "flow_api._require_predictor",
                side_effect=HTTPException(status_code=503, detail="no model"),
            ),
        ):
            response = self.client.get(
                "/api/batch/predict?symbols=" + ",".join(symbols),
                headers={"X-API-Key": self.api_key},
            )

        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(connections), 1)
        self.assertEqual(single_queries, [])
        bulk_mock.assert_called_once()
        self.assertEqual(bulk_mock.call_args.args[1], symbols)
        self.assertEqual(set(data), set(symbols))
        self.assertEqual(data["SYM0"]["model_version"], "baseline-trend")

    def test_warm_batch_skips_database(self):
        symbols = ["AAPL", "MSFT"]
        rows = self._rows()
        cache = {("ml-price-history", symbol): {"data": rows} for symbol in symbols}

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db_timescale.get_conn") as mock_conn,
            patch("flow_api.db_timescale.fetch_price_history_bulk") as mock_bulk,
            patch("flow_api.db.get_cached_data", side_effect=cache.get),
            patch(
                "flow_api._require_predictor",
                side_effect=HTTPException(status_code=503, detail="no model"),
            ),
        ):
            response = self.client.get(
                "/api/batch/predict?symbols=AAPL,MSFT",
                headers={"X-API-Key": self.api_key},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), set(symbols))
        mock_conn.assert_not_called()
        mock_bulk.assert_not_called()

    def test_prefetch_skips_unconfigured_and_swallows_database_errors(self):
        with (
            patch("flow_api.db_timescale.is_configured", return_value=False),
            patch("flow_api.db_timescale.get_conn") as mock_conn,
        ):
            flow_api._prefetch_ml_price_history(["AAPL"])
        mock_conn.assert_not_called()

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db_timescale.get_conn", side_effect=RuntimeError("down")),
        ):
            flow_api._prefetch_ml_price_history(["AAPL"])

    def test_prefetch_skips_empty_histories_and_caches_others(self):
        rows = self._rows()

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db_timescale.get_conn", return_value=MagicMock()),
            patch(
                "flow_api.db_timescale.fetch_price_history_bulk",
                return_value={"AAPL": [], "MSFT": rows},
            ),
            patch("flow_api.db.set_cached_data") as set_cached,
        ):
            flow_api._prefetch_ml_price_history(["AAPL", "MSFT"])

        set_cached.assert_called_once()
        self.assertEqual(set_cached.call_args.args[0], "ml-price-history")
        self.assertEqual(set_cached.call_args.args[2], "MSFT")
        self.assertEqual(set_cached.call_args.args[1], {"data": rows})


class TestBatchSymbolValidation(unittest.TestCase):
    """Batch routes should reject malformed or oversized symbol lists."""

    def setUp(self):
        self.client = TestClient(flow_api.app)
        self.api_key = "test-api-key-12345"

    @patch("flow_api.get_fundamentals_payload")
    def test_batch_fundamentals_rejects_invalid_symbol(self, mock_payload):
        response = self.client.post(
            "/api/batch/fundamentals",
            json=["AAPL", "../etc/passwd"],
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("not valid", response.json()["detail"])
        mock_payload.assert_not_called()

    def test_batch_fundamentals_get_rejects_invalid_symbol(self):
        response = self.client.get(
            "/api/batch/fundamentals?symbols=AAPL,%2E%2E%2Fetc%2Fpasswd",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("not valid", response.json()["detail"])

    def test_batch_fundamentals_get_rejects_empty_symbols(self):
        response = self.client.get(
            "/api/batch/fundamentals?symbols=,,",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(),
            {"detail": "Ticker symbol is not valid"},
        )

    @patch("flow_api.get_price_history_payload")
    def test_batch_price_history_rejects_invalid_symbol(self, mock_payload):
        response = self.client.post(
            "/api/batch/price-history",
            json=["AAPL;DROP", "MSFT"],
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)
        mock_payload.assert_not_called()

    @patch("flow_api.get_fundamentals_payload")
    def test_batch_fundamentals_normalizes_symbols(self, mock_payload):
        mock_payload.return_value = {"ok": True}

        response = self.client.post(
            "/api/batch/fundamentals",
            json=[" aapl ", "Msft"],
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_payload.call_args_list[0].args[0], "AAPL")
        self.assertEqual(mock_payload.call_args_list[1].args[0], "MSFT")
        self.assertEqual(set(response.json()), {"AAPL", "MSFT"})

    def test_batch_rejects_empty_symbol_list(self):
        for endpoint in ("/api/batch/fundamentals", "/api/batch/price-history"):
            with self.subTest(endpoint=endpoint):
                response = self.client.post(
                    endpoint, json=[], headers={"X-API-Key": self.api_key}
                )
                self.assertEqual(response.status_code, 422)

    def test_batch_rejects_too_many_symbols(self):
        symbols = [f"T{i}" for i in range(flow_api.MAX_BATCH_SYMBOLS + 1)]
        for endpoint in ("/api/batch/fundamentals", "/api/batch/price-history"):
            with self.subTest(endpoint=endpoint):
                response = self.client.post(
                    endpoint, json=symbols, headers={"X-API-Key": self.api_key}
                )
                self.assertEqual(response.status_code, 422)

    def test_batch_symbols_limit_still_applies_to_repeated_symbols(self):
        symbols = ["AAPL"] * (flow_api.MAX_BATCH_SYMBOLS + 1)
        with self.assertRaises(HTTPException) as ctx:
            flow_api._normalize_batch_symbols(symbols)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_batch_fundamentals_deduplicates_symbols(self):
        calls = []

        def fake_payload(symbol):
            calls.append(symbol)
            return {"symbol": symbol}

        with (
            patch(
                "flow_api.get_fundamentals_payload",
                side_effect=fake_payload,
            ),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db.set_cached_data"),
            patch("flow_api.db_timescale.get_conn", side_effect=RuntimeError("down")),
        ):
            response = self.client.post(
                "/api/batch/fundamentals",
                json=[" aapl ", "AAPL", "msft", "MSFT", "aapl"],
                headers={"X-API-Key": self.api_key},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls, ["AAPL", "MSFT"])
        self.assertEqual(list(response.json()), ["AAPL", "MSFT"])

    def test_batch_price_history_deduplicates_symbols(self):
        calls = []

        def fake_payload(symbol):
            calls.append(symbol)
            return {"data": [{"Close": 1.0}]}

        with (
            patch(
                "flow_api.get_price_history_payload",
                side_effect=fake_payload,
            ),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db.set_cached_data"),
            patch("flow_api.db_timescale.get_conn", side_effect=RuntimeError("down")),
        ):
            response = self.client.post(
                "/api/batch/price-history",
                json=[" aapl ", "AAPL", "msft", "MSFT", "aapl"],
                headers={"X-API-Key": self.api_key},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls, ["AAPL", "MSFT"])
        self.assertEqual(list(response.json()), ["AAPL", "MSFT"])

    def test_batch_calendar_deduplicates_symbols(self):
        calls = []

        def fake_calendar(symbol):
            calls.append(symbol)
            return {"symbol": symbol}

        with (
            patch("flow.get_calendar", side_effect=fake_calendar),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db.set_cached_data"),
        ):
            response = self.client.get(
                "/api/batch/calendar?symbols= aapl ,AAPL,msft,MSFT,aapl",
                headers={"X-API-Key": self.api_key},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls, ["AAPL", "MSFT"])
        self.assertEqual(list(response.json()), ["AAPL", "MSFT"])

    def test_batch_price_history_get_rejects_empty_symbols_query(self):
        response = self.client.get(
            "/api/batch/price-history?symbols=",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(),
            {"detail": "Ticker symbol is not valid"},
        )

    def test_batch_price_history_get_requires_symbols_query(self):
        response = self.client.get(
            "/api/batch/price-history",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 422)

    def test_batch_price_history_get_deduplicates_symbols(self):
        calls = []

        def fake_payload(symbol):
            calls.append(symbol)
            return {"data": [{"Close": 1.0}]}

        with (
            patch(
                "flow_api.get_price_history_payload",
                side_effect=fake_payload,
            ),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db.set_cached_data"),
            patch("flow_api.db_timescale.get_conn", side_effect=RuntimeError("down")),
        ):
            response = self.client.get(
                "/api/batch/price-history?symbols=AAPL,aapl,MSFT,msft,AAPL",
                headers={"X-API-Key": self.api_key},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls, ["AAPL", "MSFT"])
        self.assertEqual(list(response.json()), ["AAPL", "MSFT"])

    def test_normalize_batch_symbols_rejects_non_string_entries(self):
        with self.assertRaises(HTTPException) as ctx:
            flow_api._normalize_batch_symbols(["AAPL", 42])
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("must be a string", ctx.exception.detail)

    def test_normalize_batch_symbols_rejects_blank_entry(self):
        with self.assertRaises(HTTPException) as ctx:
            flow_api._normalize_batch_symbols(["AAPL", "   "])
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, "Ticker symbol is not valid")

    def test_batch_predict_deduplicates_symbols(self):
        calls = []

        def fake_predict(symbol, horizon):
            calls.append((symbol, horizon))
            return {"symbol": symbol, "horizon_days": horizon or 5}

        with (
            patch("flow_api._prefetch_ml_price_history") as prefetch,
            patch("routers.ml.predict_payload", side_effect=fake_predict),
        ):
            response = self.client.get(
                "/api/batch/predict?symbols=AAPL,aapl,MSFT,msft,AAPL",
                headers={"X-API-Key": self.api_key},
            )
        self.assertEqual(response.status_code, 200)
        prefetch.assert_called_once_with(["AAPL", "MSFT"])
        self.assertEqual(calls, [("AAPL", None), ("MSFT", None)])
        self.assertEqual(list(response.json()), ["AAPL", "MSFT"])


class TestExportEndpoints(unittest.TestCase):
    """Test cases for data export endpoints."""

    def setUp(self):
        """Set up test client."""
        self.client = TestClient(flow_api.app)
        self.api_key = "test-api-key-12345"

    @patch("flow_api.get_fundamentals_payload")
    def test_export_fundamentals_csv(self, mock_payload):
        """Test CSV export for fundamentals."""
        mock_payload.return_value = {"symbol": "AAPL", "pe_ratio": 25.5}

        response = self.client.get(
            "/api/export/fundamentals/AAPL?format=csv",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "text/csv; charset=utf-8")

    @patch("flow_api.get_fundamentals_payload")
    def test_export_fundamentals_json(self, mock_payload):
        """Test JSON export for fundamentals."""
        mock_payload.return_value = {"symbol": "AAPL", "pe_ratio": 25.5}

        response = self.client.get(
            "/api/export/fundamentals/AAPL?format=json",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)

    @patch("flow_api.get_fundamentals_payload")
    def test_export_invalid_format(self, mock_payload):
        """Test export with invalid format."""
        mock_payload.return_value = {"symbol": "AAPL"}

        response = self.client.get(
            "/api/export/fundamentals/AAPL?format=xml",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)

    @patch("flow_api.get_price_history_payload")
    def test_export_price_history_invalid_format(self, mock_payload):
        """The price-history export rejects malformed format flags too."""
        response = self.client.get(
            "/api/export/price-history/AAPL?format=xml",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(),
            {"detail": "Format must be 'csv' or 'json'"},
        )
        mock_payload.assert_not_called()

    @patch("flow_api.get_price_history_payload")
    def test_export_format_must_be_lowercase(self, mock_payload):
        response = self.client.get(
            "/api/export/price-history/AAPL?format=CSV",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 400)
        mock_payload.assert_not_called()

    def test_export_rejects_repeated_format_parameter(self):
        endpoints = (
            "/api/export/fundamentals/AAPL",
            "/api/export/price-history/AAPL",
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                response = self.client.get(
                    endpoint + "?format=csv&format=json",
                    headers={"X-API-Key": self.api_key},
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json(),
                    {"detail": "Query parameter must not be repeated"},
                )

    @patch("flow_api.get_price_history_payload")
    def test_export_price_history_empty_rows_produce_empty_csv(self, mock_payload):
        """Missing price rows export as an empty file, not a header-only CSV."""
        mock_payload.return_value = {"data": []}

        response = self.client.get(
            "/api/export/price-history/AAPL?format=csv",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "text/csv; charset=utf-8")
        self.assertEqual(response.text, "")

    @patch("flow_api.get_fundamentals_payload")
    def test_export_fundamentals_empty_list_produces_empty_csv(self, mock_payload):
        mock_payload.return_value = []

        response = self.client.get(
            "/api/export/fundamentals/AAPL?format=csv",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "")

    @patch("flow_api.get_price_history_payload")
    def test_export_price_history_partial_rows_fill_missing_cells(self, mock_payload):
        """Rows with missing columns export with empty cells, never a crash."""
        mock_payload.return_value = {
            "data": [
                {"Date": "2024-01-01", "Close": 1.0, "Volume": 10},
                {"Date": "2024-01-02"},
            ]
        }

        response = self.client.get(
            "/api/export/price-history/AAPL?format=csv",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(io.StringIO(response.text)))
        self.assertEqual(
            rows,
            [
                ["Date", "Close", "Volume"],
                ["2024-01-01", "1.0", "10"],
                ["2024-01-02", "", ""],
            ],
        )

    @patch("flow_api.get_price_history_payload")
    def test_export_price_history_top_level_list_rows(self, mock_payload):
        """A bare list of row dicts exports as CSV through the same path."""
        mock_payload.return_value = [{"Close": 2.5}]

        response = self.client.get(
            "/api/export/price-history/AAPL?format=csv",
            headers={"X-API-Key": self.api_key},
        )
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(io.StringIO(response.text)))
        self.assertEqual(rows, [["Close"], ["2.5"]])


class TestHealthEndpoints(unittest.TestCase):
    """Test cases for health check endpoints."""

    def setUp(self):
        """Set up test client."""
        self.client = TestClient(flow_api.app)

    def test_health_deps_endpoint(self):
        """Test /health/deps endpoint structure."""
        with (
            patch("requests.get") as mock_get,
            patch("db.get_cache_stats") as mock_cache,
            patch("db_timescale.get_conn") as mock_conn,
        ):
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_get.return_value = mock_response
            mock_cache.return_value = {"entries": 10}
            mock_conn_ctx = MagicMock()
            mock_conn.return_value = mock_conn_ctx
            mock_cursor = MagicMock()
            mock_conn_ctx.cursor.return_value.__enter__ = MagicMock(
                return_value=mock_cursor
            )
            mock_conn_ctx.cursor.return_value.__exit__ = MagicMock(return_value=False)
            mock_cursor.execute = MagicMock()

            response = self.client.get("/health/deps")
            self.assertIn("dependencies", response.json())


if __name__ == "__main__":
    unittest.main()
