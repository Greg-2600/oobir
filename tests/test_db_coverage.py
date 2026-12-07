"""Offline coverage tests for db.py error, eviction, and expiry branches."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db


class _DbTestCase(unittest.TestCase):
    """Base case that points db.py at a throwaway SQLite database."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "cache.db"
        self._db_file_patcher = patch.object(db, "DB_FILE", self.db_path)
        self._db_file_patcher.start()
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
        self._db_file_patcher.stop()
        self._tmpdir.cleanup()


class TestMarketHours(_DbTestCase):
    """Cover the weekday market-hours branch of _is_market_open_now."""

    def _is_open_at(self, moment):
        with patch.object(db, "datetime") as mock_datetime:
            mock_datetime.now.return_value = moment
            return db._is_market_open_now()

    def test_weekday_during_market_hours_is_open(self):
        self.assertTrue(self._is_open_at(datetime(2026, 11, 25, 10, 0)))

    def test_weekday_before_open_and_after_close_is_closed(self):
        self.assertFalse(self._is_open_at(datetime(2026, 11, 25, 9, 0)))
        self.assertFalse(self._is_open_at(datetime(2026, 11, 25, 17, 0)))

    def test_weekend_is_closed(self):
        self.assertFalse(self._is_open_at(datetime(2026, 11, 28, 10, 0)))


class TestConnectionErrors(_DbTestCase):
    """Cover rollback and error paths in connection helpers."""

    def test_get_db_connection_rolls_back_and_reraises(self):
        fake_conn = MagicMock()

        with (
            patch.object(db, "_get_conn", return_value=fake_conn),
            self.assertRaises(RuntimeError),
            db.get_db_connection() as conn,
        ):
            self.assertIs(conn, fake_conn)
            raise RuntimeError("write failed")

        fake_conn.rollback.assert_called_once()

    def test_get_cached_data_returns_none_on_database_error(self):
        with patch.object(
            db, "get_db_connection", side_effect=RuntimeError("db unavailable")
        ):
            self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))

    def test_set_cached_data_returns_false_on_database_error(self):
        with patch.object(
            db, "get_db_connection", side_effect=RuntimeError("db unavailable")
        ):
            self.assertFalse(db.set_cached_data("fundamentals", {"price": 1}, "AAPL"))

    def test_clear_cache_returns_zero_on_database_error(self):
        with patch.object(
            db, "get_db_connection", side_effect=RuntimeError("db unavailable")
        ):
            self.assertEqual(db.clear_cache(), 0)

    def test_get_cache_stats_returns_error_on_database_error(self):
        with patch.object(
            db, "get_db_connection", side_effect=RuntimeError("db unavailable")
        ):
            stats = db.get_cache_stats()

        self.assertEqual(stats, {"error": "db unavailable"})


class TestLruEviction(_DbTestCase):
    """Cover the LRU size guards in get_cached_data and set_cached_data."""

    def test_set_cached_data_evicts_oldest_when_full(self):
        with patch.object(db, "_LRU_MAX_SIZE", 1):
            db.set_cached_data("fundamentals", {"price": 1}, "AAPL")
            db.set_cached_data("fundamentals", {"price": 2}, "MSFT")

        with db._lru_lock:
            self.assertEqual(list(db._lru_cache), ["fundamentals:MSFT"])

    def test_get_cached_data_evicts_oldest_when_full(self):
        db.set_cached_data("fundamentals", {"price": 1}, "AAPL", market_aware=False)
        db.set_cached_data("fundamentals", {"price": 2}, "MSFT", market_aware=False)
        with db._lru_lock:
            db._lru_cache.clear()

        with patch.object(db, "_LRU_MAX_SIZE", 1):
            self.assertEqual(db.get_cached_data("fundamentals", "AAPL"), {"price": 1})
            self.assertEqual(db.get_cached_data("fundamentals", "MSFT"), {"price": 2})

        with db._lru_lock:
            self.assertEqual(list(db._lru_cache), ["fundamentals:MSFT"])

    def test_set_cached_data_evicts_until_payload_bytes_are_bounded(self):
        payload = {"data": "x" * 64}

        with (
            patch.object(db, "_LRU_MAX_SIZE", 500),
            patch.object(db, "_LRU_MAX_BYTES", 100),
        ):
            db.set_cached_data("fundamentals", payload, "AAPL", market_aware=False)
            db.set_cached_data("fundamentals", payload, "MSFT", market_aware=False)

        with db._lru_lock:
            self.assertLessEqual(db._lru_payload_bytes(), 100)
            self.assertEqual(list(db._lru_cache), ["fundamentals:MSFT"])

    def test_get_cached_data_evicts_until_payload_bytes_are_bounded(self):
        payload = {"data": "x" * 64}
        db.set_cached_data("fundamentals", payload, "AAPL", market_aware=False)
        db.set_cached_data("fundamentals", payload, "MSFT", market_aware=False)
        with db._lru_lock:
            db._lru_cache.clear()

        with (
            patch.object(db, "_LRU_MAX_SIZE", 500),
            patch.object(db, "_LRU_MAX_BYTES", 100),
        ):
            self.assertEqual(db.get_cached_data("fundamentals", "AAPL"), payload)
            self.assertEqual(db.get_cached_data("fundamentals", "MSFT"), payload)

        with db._lru_lock:
            self.assertLessEqual(db._lru_payload_bytes(), 100)
            self.assertEqual(list(db._lru_cache), ["fundamentals:MSFT"])

    def test_payload_larger_than_byte_cap_is_not_retained(self):
        with patch.object(db, "_LRU_MAX_BYTES", 10):
            db.set_cached_data(
                "option-chain", {"data": "x" * 64}, "AAPL", market_aware=False
            )

        with db._lru_lock:
            self.assertEqual(len(db._lru_cache), 0)


class TestClearCacheBranches(_DbTestCase):
    """Cover clearing by both endpoint and symbol."""

    def test_clear_cache_by_endpoint_and_symbol(self):
        db.set_cached_data("fundamentals", {"data": 1}, "AAPL")
        db.set_cached_data("fundamentals", {"data": 2}, "MSFT")
        db.set_cached_data("news", {"data": 3}, "AAPL")

        count = db.clear_cache(endpoint="fundamentals", symbol="AAPL")

        self.assertEqual(count, 1)
        self.assertIsNone(db.get_cached_data("fundamentals", "AAPL"))
        self.assertIsNotNone(db.get_cached_data("fundamentals", "MSFT"))
        self.assertIsNotNone(db.get_cached_data("news", "AAPL"))


class TestCacheHealth(_DbTestCase):
    """Cover the non-dict stats guard in check_cache_health."""

    def test_non_dict_stats_are_reported_as_degraded(self):
        conn_cm = MagicMock()
        conn_cm.__enter__.return_value = MagicMock()

        with (
            patch.object(db, "get_db_connection", return_value=conn_cm),
            patch.object(db, "get_cache_stats", return_value=None),
        ):
            result = db.check_cache_health()

        self.assertEqual(
            result,
            {"status": "degraded", "error": "SQLite cache stats unavailable"},
        )


class TestClearExpiredCache(_DbTestCase):
    """Cover clear_expired_cache for both the database and LRU cache."""

    def test_clears_expired_database_rows_and_lru_entries(self):
        now = datetime.now()
        expired = (now - timedelta(days=2)).isoformat()
        fresh = now.isoformat()

        with db.get_db_connection() as conn:
            for endpoint, symbol, cached_at, market_aware in (
                ("fundamentals", "OLD", expired, 1),
                ("fundamentals", "FRESH", fresh, 1),
                ("fundamentals", "PERMANENT", expired, 0),
            ):
                conn.execute(
                    "INSERT INTO cache "
                    "(endpoint, symbol, data, cached_at, market_aware) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (endpoint, symbol, "{}", cached_at, market_aware),
                )

        with db._lru_lock:
            db._lru_cache["fundamentals:OLD"] = ("{}", expired)
            db._lru_cache["fundamentals:FRESH"] = ("{}", fresh)

        self.assertEqual(db.clear_expired_cache(), 1)

        with db._lru_lock:
            self.assertNotIn("fundamentals:OLD", db._lru_cache)
            self.assertIn("fundamentals:FRESH", db._lru_cache)

        with db.get_db_connection() as conn:
            remaining = {
                row[0] for row in conn.execute("SELECT symbol FROM cache").fetchall()
            }
        self.assertEqual(remaining, {"FRESH", "PERMANENT"})

    def test_clear_expired_cache_returns_zero_on_database_error(self):
        with patch.object(
            db, "get_db_connection", side_effect=RuntimeError("db unavailable")
        ):
            self.assertEqual(db.clear_expired_cache(), 0)


if __name__ == "__main__":
    unittest.main()
