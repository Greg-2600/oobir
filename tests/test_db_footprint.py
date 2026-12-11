"""Offline checks for the SQLite cache memory budget on the small host.

The API keeps a persistent SQLite connection per worker. Its page cache and
temp store sit next to the in-memory LRU, so a large SQLite budget multiplies
the resident footprint of an otherwise small service. These tests open a
throwaway database and read the connection pragmas back, keeping the guard
deterministic and network-free.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db

MIB = 1024 * 1024


class TestSqliteMemoryBudget(unittest.TestCase):
    """The SQLite cache must not reserve the old 64 MiB working set."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "cache.db"
        self._db_file_patcher = patch.object(db, "DB_FILE", self.db_path)
        self._db_file_patcher.start()

        # The connection may already be open against another test database.
        if db._conn is not None:
            db._conn.close()
        db._conn = None
        db.init_db()

    def tearDown(self):
        if db._conn is not None:
            db._conn.close()
            db._conn = None
        with db._lru_lock:
            db._lru_cache.clear()
        self._db_file_patcher.stop()
        self._tmpdir.cleanup()

    def _pragma(self, name: str) -> int:
        """Read one integer pragma from the shared cache connection."""
        with db.get_db_connection() as conn:
            return conn.execute(f"PRAGMA {name}").fetchone()[0]

    def test_page_cache_is_capped_at_eight_mib(self):
        cache_size_kib = self._pragma("cache_size")
        self.assertEqual(cache_size_kib, -db.SQLITE_PAGE_CACHE_KIB)

        page_cache_bytes = abs(cache_size_kib) * 1024
        self.assertLessEqual(page_cache_bytes, 8 * MIB)

        # The old 64 MiB page cache could reserve 56 MiB more than this one.
        self.assertGreaterEqual(64 * MIB - page_cache_bytes, 56 * MIB)

    def test_page_cache_and_lru_fit_a_24_mib_working_set(self):
        page_cache_bytes = abs(self._pragma("cache_size")) * 1024
        self.assertLessEqual(page_cache_bytes + db._LRU_MAX_BYTES, 24 * MIB)

    def test_temp_store_does_not_live_in_process_memory(self):
        self.assertEqual(db.SQLITE_TEMP_STORE_FILE, 1)
        self.assertEqual(self._pragma("temp_store"), db.SQLITE_TEMP_STORE_FILE)


if __name__ == "__main__":
    unittest.main()
