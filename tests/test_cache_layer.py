"""Unit tests for cache layer functionality (db.py).

This module tests the SQLite-based caching system with market-aware expiration logic.
Tests cover cache operations, market state detection, and expiration behavior.
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db


class TestCacheOperations(unittest.TestCase):
    """Test basic cache CRUD operations."""

    def setUp(self):
        """Set up test database."""
        # Use in-memory SQLite for tests
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as test_db:
            self.db_path = test_db.name

        # Patch DB_FILE to use test database
        self.db_patcher = patch.object(db, "DB_FILE", Path(self.db_path))
        self.db_patcher.start()

        # Initialize test database
        db.init_db()

    def tearDown(self):
        """Clean up test database."""
        self.db_patcher.stop()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_set_and_get_cached_data(self):
        """Test storing and retrieving cached data."""
        test_data = {"price": 150.25, "volume": 1000000}
        symbol = "AAPL"
        endpoint = "fundamentals"

        # Store data
        result = db.set_cached_data(endpoint, test_data, symbol)
        self.assertTrue(result)

        # Retrieve data
        cached = db.get_cached_data(endpoint, symbol)
        self.assertIsNotNone(cached)
        self.assertEqual(cached["price"], 150.25)
        self.assertEqual(cached["volume"], 1000000)

    def test_cache_miss_returns_none(self):
        """Test that missing cache returns None."""
        cached = db.get_cached_data("nonexistent", "FAKE")
        self.assertIsNone(cached)

    def test_overwrite_existing_cache(self):
        """Test that setting cache overwrites existing entry."""
        endpoint = "price-history"
        symbol = "MSFT"

        # Store first version
        db.set_cached_data(endpoint, {"price": 100}, symbol)

        # Overwrite with new version
        db.set_cached_data(endpoint, {"price": 105}, symbol)

        # Verify new data is stored
        cached = db.get_cached_data(endpoint, symbol)
        self.assertEqual(cached["price"], 105)

    def test_clear_cache_all(self):
        """Test clearing entire cache."""
        # Store multiple entries
        db.set_cached_data("fundamentals", {"data": 1}, "AAPL")
        db.set_cached_data("news", {"data": 2}, "AAPL")
        db.set_cached_data("fundamentals", {"data": 3}, "MSFT")

        # Clear all
        count = db.clear_cache()
        self.assertEqual(count, 3)

        # Verify all cleared
        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertIsNone(db.get_cached_data("news", "AAPL"))
        self.assertIsNone(db.get_cached_data("fundamentals", "MSFT"))

    def test_clear_cache_by_endpoint(self):
        """Test clearing cache by endpoint."""
        db.set_cached_data("fundamentals", {"data": 1}, "AAPL")
        db.set_cached_data("news", {"data": 2}, "AAPL")

        # Clear only fundamentals
        count = db.clear_cache(endpoint="fundamentals")
        self.assertEqual(count, 1)

        # Verify only fundamentals cleared
        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertIsNotNone(db.get_cached_data("news", "AAPL"))

    def test_clear_cache_by_symbol(self):
        """Test clearing cache by symbol."""
        db.set_cached_data("fundamentals", {"data": 1}, "AAPL")
        db.set_cached_data("fundamentals", {"data": 2}, "MSFT")

        # Clear only AAPL
        count = db.clear_cache(symbol="AAPL")
        self.assertEqual(count, 1)

        # Verify only AAPL cleared
        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertIsNotNone(db.get_cached_data("fundamentals", "MSFT"))

    def test_clear_symbol_cache(self):
        """Test clearing all entries for a symbol."""
        db.set_cached_data("fundamentals", {"data": 1}, "AAPL")
        db.set_cached_data("news", {"data": 2}, "AAPL")
        db.set_cached_data("fundamentals", {"data": 3}, "MSFT")

        # Clear all AAPL
        count = db.clear_symbol_cache("AAPL")
        self.assertEqual(count, 2)

        # Verify AAPL cleared, MSFT remains
        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertIsNone(db.get_cached_data("news", "AAPL"))
        self.assertIsNotNone(db.get_cached_data("fundamentals", "MSFT"))


class TestMarketAwareCaching(unittest.TestCase):
    """Test market-aware expiration logic."""

    def setUp(self):
        """Set up test database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as test_db:
            self.db_path = test_db.name

        self.db_patcher = patch.object(db, "DB_FILE", Path(self.db_path))
        self.db_patcher.start()

        db.init_db()

    def tearDown(self):
        """Clean up test database."""
        self.db_patcher.stop()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _insert(self, symbol, cached_at, market_aware):
        with db._lru_lock:
            db._lru_cache.pop(f"test:{symbol}", None)
        with db.get_db_connection() as conn:
            conn.execute(
                "DELETE FROM cache WHERE endpoint = ? AND symbol = ?", ("test", symbol)
            )
            conn.execute(
                """INSERT INTO cache (endpoint, symbol, data, cached_at, market_aware)
                   VALUES (?, ?, ?, ?, ?)""",
                ("test", symbol, '{"test": true}', cached_at, market_aware),
            )

    def test_market_open_expiration(self):
        """An entry cached before the New York open is stale once the session starts."""
        cached_at = (
            datetime(2026, 12, 14, 8, 0, tzinfo=ZoneInfo("America/New_York"))
            .astimezone(UTC)
            .isoformat()
        )
        now = datetime(
            2026, 12, 14, 14, 0, tzinfo=ZoneInfo("America/New_York")
        ).astimezone(UTC)
        self._insert("OPEN", cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("test", "OPEN"))

    def test_market_closed_same_day_cache_valid(self):
        """Data cached after the open is still valid after the close."""
        cached_at = (
            datetime(2026, 12, 14, 11, 0, tzinfo=ZoneInfo("America/New_York"))
            .astimezone(UTC)
            .isoformat()
        )
        now = datetime(
            2026, 12, 14, 17, 0, tzinfo=ZoneInfo("America/New_York")
        ).astimezone(UTC)
        self._insert("CLOSED", cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.get_cached_data("test", "CLOSED"), {"test": True})

    def test_cache_older_than_24_hours_expires(self):
        """Test cache expires after 24 hours regardless of market state."""
        now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
        old_time = (now - timedelta(hours=25)).isoformat()
        self._insert("AGED", old_time, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("test", "AGED"))

    def test_non_market_aware_cache_not_expired(self):
        """Non-market-aware rows ignore the session open."""
        now = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)
        old_time = (now - timedelta(hours=2)).isoformat()
        self._insert("PLAIN", old_time, 0)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.get_cached_data("test", "PLAIN"), {"test": True})


class TestCacheStats(unittest.TestCase):
    """Test cache statistics reporting."""

    def setUp(self):
        """Set up test database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as test_db:
            self.db_path = test_db.name

        self.db_patcher = patch.object(db, "DB_FILE", Path(self.db_path))
        self.db_patcher.start()

        db.init_db()

    def tearDown(self):
        """Clean up test database."""
        self.db_patcher.stop()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_get_cache_stats(self):
        """Test cache statistics calculation."""
        # Add test data
        db.set_cached_data("fundamentals", {"data": 1}, "AAPL")
        db.set_cached_data("fundamentals", {"data": 2}, "MSFT")
        db.set_cached_data("news", {"data": 3}, "AAPL")

        stats = db.get_cache_stats()

        self.assertGreaterEqual(stats["total_entries"], 3)
        self.assertGreater(len(stats["by_endpoint"]), 0)
        endpoints = {ep["endpoint"]: ep["count"] for ep in stats["by_endpoint"]}
        self.assertGreaterEqual(endpoints.get("fundamentals", 0), 2)
        self.assertGreaterEqual(endpoints.get("news", 0), 1)

    def test_cache_stats_by_endpoint(self):
        """Test cache stats grouped by endpoint."""
        db.set_cached_data("fundamentals", {"data": 1}, "AAPL")
        db.set_cached_data("fundamentals", {"data": 2}, "MSFT")
        db.set_cached_data("news", {"data": 3}, "AAPL")

        stats = db.get_cache_stats()
        endpoints = {ep["endpoint"]: ep["count"] for ep in stats["by_endpoint"]}

        self.assertEqual(endpoints.get("fundamentals"), 2)
        self.assertEqual(endpoints.get("news"), 1)


class TestCacheDatabaseOutage(unittest.TestCase):
    """Strict cache operations surface real SQLite failures."""

    def setUp(self):
        """Point db.py at a temporary database whose cache table is missing."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as test_db:
            self.db_path = test_db.name
        self.db_patcher = patch.object(db, "DB_FILE", Path(self.db_path))
        self.db_patcher.start()
        if db._conn is not None:
            db._conn.close()
        db._conn = None
        db.init_db()
        with db.get_db_connection() as conn:
            conn.execute("DROP TABLE cache")

    def tearDown(self):
        """Close the connection and remove the temporary database."""
        if db._conn is not None:
            db._conn.close()
            db._conn = None
        self.db_patcher.stop()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_strict_operations_raise_on_sqlite_outage(self):
        operations = (
            ("get_cache_stats", lambda: db.get_cache_stats(strict=True)),
            ("clear_cache", lambda: db.clear_cache(strict=True)),
            ("clear_symbol_cache", lambda: db.clear_symbol_cache("AAPL", strict=True)),
            ("clear_expired_cache", lambda: db.clear_expired_cache(strict=True)),
        )
        for name, operation in operations:
            with (
                self.subTest(operation=name),
                self.assertRaises(sqlite3.OperationalError),
            ):
                operation()

    def test_non_strict_operations_keep_fallbacks(self):
        self.assertEqual(db.get_cache_stats(), {"error": "no such table: cache"})
        self.assertEqual(db.clear_cache(), 0)
        self.assertEqual(db.clear_expired_cache(), 0)


class TestDataSerialization(unittest.TestCase):
    """Test data serialization and deserialization."""

    def setUp(self):
        """Set up test database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as test_db:
            self.db_path = test_db.name

        self.db_patcher = patch.object(db, "DB_FILE", Path(self.db_path))
        self.db_patcher.start()

        db.init_db()

    def tearDown(self):
        """Clean up test database."""
        self.db_patcher.stop()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_complex_data_serialization(self):
        """Test caching complex nested data structures."""
        complex_data = {
            "stocks": [
                {"symbol": "AAPL", "price": 150.25, "change": -2.5},
                {"symbol": "MSFT", "price": 320.10, "change": 1.2},
            ],
            "summary": {
                "total_value": 470.35,
                "trending": True,
                "sectors": ["tech", "software"],
            },
        }

        db.set_cached_data("complex", complex_data, "TEST")
        cached = db.get_cached_data("complex", "TEST")

        self.assertEqual(cached["stocks"][0]["symbol"], "AAPL")
        self.assertEqual(cached["summary"]["total_value"], 470.35)
        self.assertIn("tech", cached["summary"]["sectors"])

    def test_empty_data_caching(self):
        """Test caching empty data structures."""
        db.set_cached_data("empty", {}, "EMPTY")
        cached = db.get_cached_data("empty", "EMPTY")
        self.assertEqual(cached, {})

    def test_list_data_caching(self):
        """Test caching list data structures."""
        list_data = ["AAPL", "MSFT", "TSLA", "GOOGL"]
        db.set_cached_data("tickers", list_data, "WATCHLIST")
        cached = db.get_cached_data("tickers", "WATCHLIST")
        self.assertEqual(cached, list_data)


if __name__ == "__main__":
    unittest.main()
