"""Unit tests for cache layer functionality (db.py).

This module tests the SQLite-based caching system with market-aware expiration logic.
Tests cover cache operations, market state detection, and expiration behavior.
Edge-case classes pin the exact TTL and session-open boundaries, zero and
negative TTL handling, literal (unnormalized) cache keys, and missing or
corrupt cache rows.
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


def _et(year, month, day, hour, minute, second=0):
    """Return an aware datetime on the America/New_York clock."""
    return datetime(
        year, month, day, hour, minute, second, tzinfo=ZoneInfo("America/New_York")
    )


def _insert_raw(endpoint, symbol, data_str, cached_at, market_aware):
    """Insert a cache row verbatim, bypassing set_cached_data serialization."""
    with db._lru_lock:
        db._lru_cache.pop(f"{endpoint}:{symbol}", None)
    with db.get_db_connection() as conn:
        conn.execute(
            "DELETE FROM cache WHERE endpoint = ? AND symbol = ?", (endpoint, symbol)
        )
        conn.execute(
            """INSERT INTO cache (endpoint, symbol, data, cached_at, market_aware)
               VALUES (?, ?, ?, ?, ?)""",
            (endpoint, symbol, data_str, cached_at, market_aware),
        )


class _EdgeCaseBase(unittest.TestCase):
    """Base case pointing db.py at a throwaway database and an empty LRU."""

    def setUp(self):
        """Set up test database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as test_db:
            self.db_path = test_db.name

        self.db_patcher = patch.object(db, "DB_FILE", Path(self.db_path))
        self.db_patcher.start()
        if db._conn is not None:
            db._conn.close()
        db._conn = None
        db.init_db()
        with db._lru_lock:
            db._lru_cache.clear()

    def tearDown(self):
        """Clean up test database."""
        if db._conn is not None:
            db._conn.close()
            db._conn = None
        self.db_patcher.stop()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)
        with db._lru_lock:
            db._lru_cache.clear()


class TestTtlExpiryBoundary(_EdgeCaseBase):
    """Expiry draws its boundaries exclusively: exact TTL and exact open."""

    def test_entry_at_exact_ttl_is_still_served(self):
        """A 24-hour-old entry is valid; expiry needs more than the TTL."""
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)  # Saturday: cap only
        cached_at = (now - timedelta(seconds=db.ABSOLUTE_TTL_SECONDS)).isoformat()
        _insert_raw("test", "EDGE", '{"test": true}', cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.get_cached_data("test", "EDGE"), {"test": True})

    def test_entry_one_second_past_ttl_is_expired(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        cached_at = (now - timedelta(seconds=db.ABSOLUTE_TTL_SECONDS + 1)).isoformat()
        _insert_raw("test", "EDGE", '{"test": true}', cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("test", "EDGE"))

    def test_should_expire_cache_draws_the_ttl_boundary_exactly(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        exact = (now - timedelta(seconds=db.ABSOLUTE_TTL_SECONDS)).isoformat()
        past = (now - timedelta(seconds=db.ABSOLUTE_TTL_SECONDS + 1)).isoformat()

        self.assertFalse(db._should_expire_cache(exact, now=now))
        self.assertTrue(db._should_expire_cache(past, now=now))

    def test_clear_expired_cache_keeps_entry_at_exact_ttl(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        exact = (now - timedelta(seconds=db.ABSOLUTE_TTL_SECONDS)).isoformat()
        _insert_raw("test", "KEEP", '{"test": true}', exact, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.clear_expired_cache(), 0)
            self.assertIsNotNone(db.get_cached_data("test", "KEEP"))

    def test_clear_expired_cache_removes_entry_past_ttl(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        past = (now - timedelta(seconds=db.ABSOLUTE_TTL_SECONDS + 1)).isoformat()
        _insert_raw("test", "OLD", '{"test": true}', past, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.clear_expired_cache(), 1)
            self.assertIsNone(db.get_cached_data("test", "OLD"))

    def test_stale_read_serves_entries_beyond_the_ttl(self):
        """get_stale_cached_data is the fallback once the 24-hour cap trips."""
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        past = (now - timedelta(seconds=db.ABSOLUTE_TTL_SECONDS + 1)).isoformat()
        _insert_raw("test", "OLD", '{"test": true}', past, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("test", "OLD"))
            self.assertEqual(db.get_stale_cached_data("test", "OLD"), {"test": True})

    def test_entry_cached_exactly_at_the_open_is_served(self):
        """An entry written at 9:30:00 ET is not older than the session open."""
        now = _et(2026, 12, 14, 10, 0).astimezone(UTC)  # Monday, mid-session
        cached_at = _et(2026, 12, 14, 9, 30, 0).astimezone(UTC).isoformat()
        _insert_raw("test", "ATOPEN", '{"test": true}', cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.get_cached_data("test", "ATOPEN"), {"test": True})

    def test_entry_cached_one_second_before_the_open_expires(self):
        now = _et(2026, 12, 14, 10, 0).astimezone(UTC)
        cached_at = _et(2026, 12, 14, 9, 29, 59).astimezone(UTC).isoformat()
        _insert_raw("test", "PREOPEN", '{"test": true}', cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("test", "PREOPEN"))


class TestTtlZeroAndNegative(_EdgeCaseBase):
    """A zero or negative ABSOLUTE_TTL_SECONDS expires entries immediately."""

    def test_should_expire_with_zero_and_negative_ttl(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        fresh = now.isoformat()
        aged = (now - timedelta(seconds=1)).isoformat()

        with patch.object(db, "ABSOLUTE_TTL_SECONDS", 0):
            self.assertFalse(db._should_expire_cache(fresh, now=now))
            self.assertTrue(db._should_expire_cache(aged, now=now))
        with patch.object(db, "ABSOLUTE_TTL_SECONDS", -1):
            self.assertTrue(db._should_expire_cache(fresh, now=now))
            self.assertTrue(db._should_expire_cache(aged, now=now))

    def test_zero_ttl_expires_any_aged_entry(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        cached_at = (now - timedelta(seconds=1)).isoformat()
        _insert_raw("test", "ZERO", '{"test": true}', cached_at, 1)

        with (
            patch.object(db, "ABSOLUTE_TTL_SECONDS", 0),
            patch.object(db, "_utcnow", return_value=now),
        ):
            self.assertIsNone(db.get_cached_data("test", "ZERO"))

    def test_zero_ttl_serves_entry_written_at_the_current_instant(self):
        """Only an entry with exactly zero age survives a zero TTL."""
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        _insert_raw("test", "NOW", '{"test": true}', now.isoformat(), 1)

        with (
            patch.object(db, "ABSOLUTE_TTL_SECONDS", 0),
            patch.object(db, "_utcnow", return_value=now),
        ):
            self.assertEqual(db.get_cached_data("test", "NOW"), {"test": True})

    def test_negative_ttl_expires_even_a_zero_age_entry(self):
        """A negative TTL marks every entry, including just-written ones."""
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        _insert_raw("test", "NEG", '{"test": true}', now.isoformat(), 1)

        with (
            patch.object(db, "ABSOLUTE_TTL_SECONDS", -1),
            patch.object(db, "_utcnow", return_value=now),
        ):
            self.assertIsNone(db.get_cached_data("test", "NEG"))

    def test_zero_ttl_maintenance_clears_all_market_aware_rows(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        cached_at = (now - timedelta(seconds=5)).isoformat()
        _insert_raw("test", "ZERO", '{"test": true}', cached_at, 1)

        with (
            patch.object(db, "ABSOLUTE_TTL_SECONDS", 0),
            patch.object(db, "_utcnow", return_value=now),
        ):
            self.assertEqual(db.clear_expired_cache(), 1)
        self.assertIsNone(db.get_stale_cached_data("test", "ZERO"))

    def test_future_cached_at_is_treated_as_fresh(self):
        """A timestamp ahead of the clock has negative age and is not expired."""
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        future = (now + timedelta(hours=1)).isoformat()
        _insert_raw("test", "FUTURE", '{"test": true}', future, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.get_cached_data("test", "FUTURE"), {"test": True})
            self.assertEqual(db.clear_expired_cache(), 0)


class TestCacheKeyNormalization(_EdgeCaseBase):
    """Cache keys are the literal endpoint:symbol pair, with no normalization."""

    def test_symbol_case_is_significant(self):
        """Keys are not case-folded: aapl and AAPL are different entries."""
        db.set_cached_data("fundamentals", {"case": "upper"}, "AAPL")

        self.assertIsNone(db.get_cached_data("fundamentals", "aapl"))
        self.assertEqual(db.get_cached_data("fundamentals", "AAPL"), {"case": "upper"})

    def test_endpoint_case_is_significant(self):
        db.set_cached_data("Fundamentals", {"case": "upper"}, "AAPL")

        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))

    def test_surrounding_whitespace_is_significant(self):
        """Keys are not trimmed: padded variants miss the cached row."""
        db.set_cached_data("fundamentals", {"v": 1}, "AAPL")

        self.assertIsNone(db.get_cached_data("fundamentals", " AAPL"))
        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL "))
        self.assertEqual(db.get_cached_data("fundamentals", "AAPL"), {"v": 1})

    def test_case_variants_are_stored_as_distinct_rows(self):
        db.set_cached_data("fundamentals", {"v": 1}, "BRK.B")
        db.set_cached_data("fundamentals", {"v": 2}, "brk.b")
        db.set_cached_data("fundamentals", {"v": 3}, "Brk.B")

        self.assertEqual(db.get_cached_data("fundamentals", "BRK.B"), {"v": 1})
        self.assertEqual(db.get_cached_data("fundamentals", "brk.b"), {"v": 2})
        self.assertEqual(db.get_cached_data("fundamentals", "Brk.B"), {"v": 3})
        self.assertEqual(db.get_cache_stats()["total_entries"], 3)

    def test_clear_symbol_cache_matches_the_exact_symbol_only(self):
        db.set_cached_data("fundamentals", {"v": 1}, "AAPL")
        db.set_cached_data("news", {"v": 2}, "AAPL")

        self.assertEqual(db.clear_symbol_cache("aapl"), 0)
        self.assertIsNotNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertIsNotNone(db.get_cached_data("news", "AAPL"))

        self.assertEqual(db.clear_symbol_cache("AAPL"), 2)
        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertIsNone(db.get_cached_data("news", "AAPL"))


class TestMissingAndCorruptEntries(_EdgeCaseBase):
    """Missing rows read as misses; corrupt rows never raise to callers."""

    def test_missing_entry_has_no_stale_fallback(self):
        self.assertIsNone(db.get_stale_cached_data("test", "MISSING"))

    def test_corrupt_json_payload_is_not_served(self):
        """A truncated JSON payload reads as a miss, not an exception."""
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        cached_at = (now - timedelta(minutes=1)).isoformat()
        _insert_raw("test", "CORRUPT", '{"price": 150.', cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("test", "CORRUPT"))

    def test_corrupt_json_payload_has_no_stale_fallback(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        cached_at = (now - timedelta(minutes=1)).isoformat()
        _insert_raw("test", "CORRUPT", '{"price": 150.', cached_at, 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_stale_cached_data("test", "CORRUPT"))

    def test_corrupt_json_row_is_still_counted_and_cleared(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        cached_at = (now - timedelta(minutes=1)).isoformat()
        _insert_raw("test", "CORRUPT", "{not json", cached_at, 1)

        self.assertEqual(db.get_cache_stats()["total_entries"], 1)
        self.assertEqual(db.clear_cache(), 1)
        self.assertIsNone(db.get_cached_data("test", "CORRUPT"))

    def test_corrupt_timestamp_row_is_expired_but_stale_served(self):
        """An unreadable cached_at expires the row; fallback still serves it."""
        now = _et(2026, 12, 14, 10, 0).astimezone(UTC)
        _insert_raw("test", "BADTIME", '{"test": true}', "not-a-timestamp", 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("test", "BADTIME"))
            self.assertEqual(
                db.get_stale_cached_data("test", "BADTIME"), {"test": True}
            )

    def test_corrupt_timestamp_row_is_removed_by_maintenance(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        _insert_raw("test", "BADTIME", '{"test": true}', "not-a-timestamp", 1)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.clear_expired_cache(), 1)
        self.assertIsNone(db.get_stale_cached_data("test", "BADTIME"))

    def test_row_with_null_market_aware_is_served_within_the_ttl(self):
        """A missing market_aware flag degrades to non-market-aware behavior."""
        now = _et(2026, 12, 14, 10, 0).astimezone(UTC)
        cached_at = _et(2026, 12, 14, 8, 0).astimezone(UTC).isoformat()
        _insert_raw("test", "NULLFLAG", '{"test": true}', cached_at, None)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.get_cached_data("test", "NULLFLAG"), {"test": True})


if __name__ == "__main__":
    unittest.main()
