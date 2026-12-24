"""Offline coverage tests for db.py error, eviction, and expiry branches."""

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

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


ET = ZoneInfo("America/New_York")


def _et(year, month, day, hour, minute, second=0):
    return datetime(year, month, day, hour, minute, second, tzinfo=ET)


class TestMarketHours(_DbTestCase):
    """The cash session follows America/New_York, including daylight time."""

    def test_weekday_during_market_hours_is_open(self):
        # Wednesday 25 Nov 2026 10:00 ET is inside the session.
        self.assertTrue(db._is_market_open_now(_et(2026, 11, 25, 10, 0)))

    def test_weekday_before_open_and_after_close_is_closed(self):
        self.assertFalse(db._is_market_open_now(_et(2026, 11, 25, 9, 0)))
        self.assertFalse(db._is_market_open_now(_et(2026, 11, 25, 16, 1)))
        self.assertTrue(db._is_market_open_now(_et(2026, 11, 25, 9, 30)))
        self.assertTrue(db._is_market_open_now(_et(2026, 11, 25, 16, 0)))

    def test_weekend_is_closed(self):
        # Saturday 28 Nov 2026.
        self.assertFalse(db._is_market_open_now(_et(2026, 11, 28, 10, 0)))

    def test_open_follows_daylight_time_not_a_fixed_utc_offset(self):
        """9:30 ET is 13:30 UTC in July and 14:30 UTC in December."""
        july_before = datetime(2026, 7, 14, 13, 29, tzinfo=UTC)
        july_open = datetime(2026, 7, 14, 13, 30, tzinfo=UTC)
        december_before = datetime(2026, 12, 14, 14, 29, tzinfo=UTC)
        december_open = datetime(2026, 12, 14, 14, 30, tzinfo=UTC)

        self.assertFalse(db._is_market_open_now(july_before))
        self.assertTrue(db._is_market_open_now(july_open))
        self.assertFalse(db._is_market_open_now(december_before))
        self.assertTrue(db._is_market_open_now(december_open))


class TestSessionExpiry(_DbTestCase):
    """Market-aware rows expire at the New York open, with a 24-hour cap."""

    def _insert(self, symbol, cached_at, market_aware=1):
        with db.get_db_connection() as conn:
            conn.execute(
                "INSERT INTO cache "
                "(endpoint, symbol, data, cached_at, market_aware) "
                "VALUES (?, ?, ?, ?, ?)",
                ("price-history", symbol, '{"price": 1}', cached_at, market_aware),
            )

    def test_timeline_from_the_readme(self):
        """Pre-open data dies at the open; post-open data lasts until the next open."""
        monday_preopen = _et(2026, 12, 14, 9, 20).astimezone(UTC).isoformat()
        monday_refresh = _et(2026, 12, 14, 11, 0).astimezone(UTC).isoformat()

        self.assertFalse(
            db._should_expire_cache(monday_preopen, now=_et(2026, 12, 14, 9, 20))
        )
        self.assertTrue(
            db._should_expire_cache(monday_preopen, now=_et(2026, 12, 14, 9, 30))
        )
        self.assertFalse(
            db._should_expire_cache(monday_refresh, now=_et(2026, 12, 14, 14, 0))
        )
        self.assertFalse(
            db._should_expire_cache(monday_refresh, now=_et(2026, 12, 14, 17, 0))
        )
        self.assertFalse(
            db._should_expire_cache(monday_refresh, now=_et(2026, 12, 15, 9, 20))
        )
        self.assertTrue(
            db._should_expire_cache(monday_refresh, now=_et(2026, 12, 15, 9, 31))
        )

    def test_weekend_uses_only_the_24_hour_cap(self):
        friday_afternoon = _et(2026, 12, 11, 15, 0).astimezone(UTC).isoformat()
        self.assertFalse(
            db._should_expire_cache(friday_afternoon, now=_et(2026, 12, 12, 12, 0))
        )

    def test_absolute_ttl_expires_before_the_open(self):
        cached_at = _et(2026, 12, 13, 8, 0).astimezone(UTC).isoformat()
        self.assertTrue(db._should_expire_cache(cached_at, now=_et(2026, 12, 14, 9, 0)))

    def test_sqlite_utc_timestamp_is_not_read_as_local_time(self):
        """``CURRENT_TIMESTAMP`` has no offset and is UTC."""
        # 13:00 UTC on 14 Dec 2026 is 08:00 ET, before the open.
        # 15:00 UTC is 10:00 ET, after the open.
        self.assertTrue(
            db._should_expire_cache(
                "2026-12-14 13:00:00",
                now=datetime(2026, 12, 14, 15, 0, tzinfo=UTC),
            )
        )
        self.assertFalse(
            db._should_expire_cache(
                "2026-12-14 15:00:00",
                now=datetime(2026, 12, 14, 15, 30, tzinfo=UTC),
            )
        )

    def test_unparseable_timestamp_expires(self):
        self.assertTrue(db._should_expire_cache("not-a-timestamp"))

    def test_get_hides_session_stale_rows_but_keeps_them_for_fallback(self):
        cached_at = _et(2026, 12, 14, 8, 0).astimezone(UTC).isoformat()
        self._insert("AAPL", cached_at)
        now = _et(2026, 12, 14, 10, 0).astimezone(UTC)
        with patch.object(db, "_utcnow", return_value=now):
            self.assertIsNone(db.get_cached_data("price-history", "AAPL"))
            self.assertEqual(
                db.get_stale_cached_data("price-history", "AAPL"), {"price": 1}
            )

    def test_non_market_aware_row_survives_the_session_open(self):
        cached_at = _et(2026, 12, 14, 8, 0).astimezone(UTC).isoformat()
        self._insert("MSFT", cached_at, market_aware=0)
        now = _et(2026, 12, 14, 10, 0).astimezone(UTC)
        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.get_cached_data("price-history", "MSFT"), {"price": 1})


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

    def test_strict_cache_operations_reraise_database_errors(self):
        operations = {
            "clear_cache": lambda: db.clear_cache(strict=True),
            "clear_symbol_cache": lambda: db.clear_symbol_cache("AAPL", strict=True),
            "clear_expired_cache": lambda: db.clear_expired_cache(strict=True),
            "get_cache_stats": lambda: db.get_cache_stats(strict=True),
        }
        for name, operation in operations.items():
            with (
                self.subTest(operation=name),
                patch.object(
                    db,
                    "get_db_connection",
                    side_effect=sqlite3.OperationalError("database is locked"),
                ),
                self.assertRaises(sqlite3.OperationalError),
            ):
                operation()

    def test_check_cache_health_degrades_on_database_outage(self):
        with patch.object(
            db,
            "get_db_connection",
            side_effect=sqlite3.OperationalError("/secret/cache.db is locked"),
        ):
            result = db.check_cache_health()

        self.assertEqual(result["status"], "degraded")
        self.assertNotIn("/secret", str(result))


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
        now = _et(2026, 12, 14, 11, 0).astimezone(UTC)
        expired = _et(2026, 12, 12, 11, 0).astimezone(UTC).isoformat()
        session_stale = _et(2026, 12, 14, 8, 0).astimezone(UTC).isoformat()
        fresh = _et(2026, 12, 14, 10, 0).astimezone(UTC).isoformat()

        with db.get_db_connection() as conn:
            for endpoint, symbol, cached_at, market_aware in (
                ("fundamentals", "OLD", expired, 1),
                ("fundamentals", "PREOPEN", session_stale, 1),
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
            db._lru_cache["fundamentals:PREOPEN"] = ("{}", session_stale)
            db._lru_cache["fundamentals:FRESH"] = ("{}", fresh)

        with patch.object(db, "_utcnow", return_value=now):
            self.assertEqual(db.clear_expired_cache(), 2)

        with db._lru_lock:
            self.assertNotIn("fundamentals:OLD", db._lru_cache)
            self.assertNotIn("fundamentals:PREOPEN", db._lru_cache)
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
