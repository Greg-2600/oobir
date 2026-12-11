"""Offline tests for serving stale cache data when yfinance fails."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db
import flow
import flow_api


def _expire(endpoint, symbol):
    """Mark an existing cache row as expired and drop it from the LRU."""
    old = (datetime.now() - timedelta(days=2)).isoformat()
    with db.get_db_connection() as conn:
        conn.execute(
            "UPDATE cache SET cached_at = ? WHERE endpoint = ? AND symbol = ?",
            (old, endpoint, symbol),
        )
    with db._lru_lock:
        db._lru_cache.pop(f"{endpoint}:{symbol}", None)


def _reset_connection():
    """Close the main-thread connection so TestClient's worker can open one."""
    if db._conn is not None:
        db._conn.close()
        db._conn = None


class TestStaleCacheReads(unittest.TestCase):
    """Cover db.get_stale_cached_data without touching the network."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_file = Path(self._tmpdir.name) / "cache.db"
        self._patcher = patch.object(db, "DB_FILE", self._db_file)
        self._patcher.start()
        db._conn = None
        db.init_db()
        with db._lru_lock:
            db._lru_cache.clear()

    def tearDown(self):
        if db._conn is not None:
            db._conn.close()
            db._conn = None
        with db._lru_lock:
            db._lru_cache.clear()
        self._patcher.stop()
        self._tmpdir.cleanup()

    def test_expired_entry_is_hidden_normally_but_available_as_stale(self):
        db.set_cached_data("fundamentals", {"price": 123}, "AAPL")
        _expire("fundamentals", "AAPL")

        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertEqual(
            db.get_stale_cached_data("fundamentals", "AAPL"), {"price": 123}
        )

    def test_stale_lru_entry_is_returned_without_hitting_sqlite(self):
        old = (datetime.now() - timedelta(days=2)).isoformat()
        with db._lru_lock:
            db._lru_cache["fundamentals:AAPL"] = ('{"price": 9}', old)

        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertEqual(db.get_stale_cached_data("fundamentals", "AAPL"), {"price": 9})

    def test_missing_entry_has_no_stale_fallback(self):
        self.assertIsNone(db.get_stale_cached_data("fundamentals", "NONE"))


class TestStaleCacheRoutes(unittest.TestCase):
    """Verify data routes fall back to stale cache on MarketDataError."""

    def setUp(self):
        _reset_connection()
        self.client = TestClient(flow_api.app)
        with db._lru_lock:
            db._lru_cache.clear()

    def test_with_cache_route_serves_stale_payload(self):
        db.set_cached_data("analyst-targets", {"target": 200}, "AAPL")
        _expire("analyst-targets", "AAPL")
        _reset_connection()

        with patch.object(
            flow,
            "get_analyst_price_targets",
            side_effect=flow.MarketDataError("rate limited"),
        ):
            response = self.client.get("/api/analyst-targets/AAPL")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"target": 200})

    def test_with_cache_route_still_returns_503_without_stale_data(self):
        with patch.object(
            flow,
            "get_analyst_price_targets",
            side_effect=flow.MarketDataError("rate limited"),
        ):
            response = self.client.get("/api/analyst-targets/MSFT")

        self.assertEqual(response.status_code, 503)

    def test_price_history_route_serves_stale_payload(self):
        stale = {"data": [{"Date": "2024-01-01", "Close": 10.0}]}
        db.set_cached_data("price-history", stale, "AAPL")
        _expire("price-history", "AAPL")
        _reset_connection()

        with (
            patch.object(
                flow_api.db_timescale, "get_conn", side_effect=RuntimeError("offline")
            ),
            patch.object(
                flow,
                "get_price_history",
                side_effect=flow.MarketDataError("rate limited"),
            ),
        ):
            response = self.client.get("/api/price-history/AAPL")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), stale)

    def test_ml_price_history_serves_stale_payload(self):
        from yfinance.exceptions import YFRateLimitError

        stale = {"data": [{"Date": "2024-01-01", "Close": 10.0}]}
        db.set_cached_data("ml-price-history", stale, "AAPL")
        _expire("ml-price-history", "AAPL")

        with (
            patch.object(
                flow_api.db_timescale, "get_conn", side_effect=RuntimeError("offline")
            ),
            patch("yfinance.Ticker", side_effect=YFRateLimitError()),
        ):
            result = flow_api.get_ml_price_history_payload("AAPL")

        self.assertEqual(result, stale)

    def test_ml_price_history_uses_stooq_when_no_stale_payload(self):
        from yfinance.exceptions import YFRateLimitError

        rows = [
            {
                "Date": "2024-01-02",
                "Open": 9.5,
                "High": 11.0,
                "Low": 9.0,
                "Close": 10.5,
                "Volume": 1000.0,
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            }
        ]
        with (
            patch("db.get_cached_data", return_value=None),
            patch.object(
                flow_api.db_timescale, "get_conn", side_effect=RuntimeError("offline")
            ),
            patch("yfinance.Ticker", side_effect=YFRateLimitError()),
            patch("db.get_stale_cached_data", return_value=None),
            patch.object(
                flow_api.market_data_fallback,
                "fetch_price_history",
                return_value=rows,
            ) as fallback,
            patch.object(flow_api.db, "set_cached_data") as set_cached,
        ):
            result = flow_api.get_ml_price_history_payload("AAPL")

        self.assertEqual(result, {"data": rows})
        fallback.assert_called_once_with("AAPL", max_rows=flow_api.ML_HISTORY_LIMIT)
        set_cached.assert_called_once_with("ml-price-history", {"data": rows}, "AAPL")


if __name__ == "__main__":
    unittest.main()
