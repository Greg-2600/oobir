"""Offline unit tests for scripts/load_fundamentals.py.

PostgreSQL connections are mocked so the loader can be exercised
deterministically without a live database or any network access.
"""

import json
import os
import runpy
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from psycopg2.extras import Json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import load_fundamentals as loader

FIXED_NOW = datetime(2024, 1, 5, 12, 0, tzinfo=UTC)


class FixedDateTime(datetime):
    """Drop-in replacement for the module datetime with a frozen clock."""

    @classmethod
    def now(cls, tz=None):
        return FIXED_NOW if tz is None else FIXED_NOW.astimezone(tz)


class OverflowDateTime(datetime):
    """Datetime whose fromtimestamp always overflows."""

    @classmethod
    def fromtimestamp(cls, timestamp, tz=None):
        raise OverflowError("timestamp out of range")


def sql_text(composed):
    """Flatten a psycopg2.sql.Composed tree into readable SQL text."""
    parts = []
    for item in composed.seq:
        if hasattr(item, "seq"):
            parts.append(sql_text(item))
        elif hasattr(item, "string"):
            parts.append(item.string)
        else:
            parts.append("%s")
    return "".join(parts)


def fake_conn():
    conn = MagicMock()
    cursor = MagicMock()
    conn.cursor.return_value.__enter__ = MagicMock(return_value=cursor)
    conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
    return conn, cursor


class TestGetConn(unittest.TestCase):
    def test_uses_environment_overrides(self):
        env = {
            "PGHOST": "db",
            "PGPORT": "6543",
            "PGDATABASE": "fundamentals",
            "PGUSER": "reader",
            "PGPASSWORD": "not-a-real-secret",
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(loader.psycopg2, "connect") as connect,
        ):
            loader.get_conn()

        connect.assert_called_once_with(
            host="db",
            port=6543,
            dbname="fundamentals",
            user="reader",
            password="not-a-real-secret",
        )

    def test_uses_defaults_when_environment_is_empty(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(loader.psycopg2, "connect") as connect,
        ):
            loader.get_conn()

        connect.assert_called_once_with(
            host="localhost",
            port=5432,
            dbname="oobir",
            user="oobir",
            password="oobir",
        )


class TestParseTimestamp(unittest.TestCase):
    def test_uses_fetched_at_when_present(self):
        self.assertEqual(
            loader._parse_timestamp({"_fetched_at": "2024-01-02T03:04:05+00:00"}),
            datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC),
        )

    def test_falls_back_to_current_time(self):
        with patch.object(loader, "datetime", FixedDateTime):
            self.assertEqual(loader._parse_timestamp({}), FIXED_NOW)


class TestConvertEpoch(unittest.TestCase):
    def test_positive_numbers_convert_to_utc_datetime(self):
        expected = datetime(2024, 1, 1, tzinfo=UTC)
        self.assertEqual(loader._convert_epoch(1704067200), expected)
        self.assertEqual(loader._convert_epoch(1704067200.0), expected)

    def test_non_positive_and_non_numeric_values_return_none(self):
        for value in (0, -1, None, "2024-01-01", object()):
            self.assertIsNone(loader._convert_epoch(value))

    def test_out_of_range_timestamp_returns_none(self):
        with patch.object(loader, "datetime", OverflowDateTime):
            self.assertIsNone(loader._convert_epoch(1e30))


class TestTickerFromFilename(unittest.TestCase):
    def test_fundamentals_suffix_is_removed(self):
        self.assertEqual(
            loader.ticker_from_filename(Path("AAPL_fundamentals.json")), "AAPL"
        )

    def test_other_files_use_stem(self):
        self.assertEqual(loader.ticker_from_filename(Path("MSFT.json")), "MSFT")


class TestLoadFile(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp_dir.name) / "AAPL_fundamentals.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_inserts_mapped_fields_and_converts_dividend_date(self):
        info = {
            "_fetched_at": "2024-01-02T03:04:05+00:00",
            "shortName": "Apple Inc.",
            "marketCap": 3_000_000_000_000,
            "exDividendDate": 1704067200,
            "trailingPE": None,
            "someUnmappedField": "ignored",
        }
        self.path.write_text(json.dumps(info))
        conn, cursor = fake_conn()

        with patch("builtins.print") as output:
            count = loader.load_file(conn, self.path)

        self.assertEqual(count, 1)
        output.assert_called_once_with("Loaded AAPL fundamentals (6 fields)")
        query, values = cursor.execute.call_args.args
        text = sql_text(query)
        self.assertIn("INSERT INTO fundamentals", text)
        self.assertIn("ON CONFLICT (ticker, fetched_at) DO NOTHING", text)
        self.assertIn("ticker", text)
        self.assertIn("fetched_at", text)
        self.assertIn("raw_info", text)
        self.assertIn("short_name", text)
        self.assertIn("market_cap", text)
        self.assertIn("ex_dividend_date", text)
        self.assertNotIn("trailing_pe", text)
        self.assertEqual(text.count("%s"), len(values))

        self.assertEqual(values[0], "AAPL")
        self.assertEqual(values[1], datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC))
        self.assertIsInstance(values[2], Json)
        self.assertEqual(values[2].adapted, info)
        self.assertEqual(
            values[3:],
            [
                "Apple Inc.",
                3_000_000_000_000,
                datetime(2024, 1, 1, tzinfo=UTC),
            ],
        )

    def test_uses_current_time_when_fetched_at_is_absent(self):
        self.path.write_text(json.dumps({"shortName": "Apple Inc."}))
        conn, cursor = fake_conn()

        with (
            patch.object(loader, "datetime", FixedDateTime),
            patch("builtins.print"),
        ):
            loader.load_file(conn, self.path)

        _, values = cursor.execute.call_args.args
        self.assertEqual(values[1], FIXED_NOW)


class TestMain(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_missing_data_dir_exits(self):
        missing = self.data_dir / "missing"
        with (
            patch.object(sys, "argv", ["prog", "--data-dir", str(missing)]),
            self.assertRaises(SystemExit) as raised,
        ):
            loader.main()

        self.assertIn("Data dir not found", str(raised.exception))

    def test_script_entrypoint_exits_when_data_dir_is_missing(self):
        missing = self.data_dir / "missing"
        with (
            patch.object(sys, "argv", ["prog", "--data-dir", str(missing)]),
            patch.dict(sys.modules),
            self.assertRaises(SystemExit),
        ):
            sys.modules.pop("scripts.load_fundamentals", None)
            runpy.run_module("scripts.load_fundamentals", run_name="__main__")

    def test_no_files_returns_zero(self):
        with (
            patch.object(sys, "argv", ["prog", "--data-dir", str(self.data_dir)]),
            patch("builtins.print") as output,
        ):
            self.assertEqual(loader.main(), 0)

        output.assert_called_once_with(
            f"No fundamentals files found in {self.data_dir}"
        )

    def test_loads_every_file_and_commits(self):
        (self.data_dir / "AAPL_fundamentals.json").write_text(
            json.dumps({"shortName": "Apple Inc."})
        )
        (self.data_dir / "MSFT_fundamentals.json").write_text(
            json.dumps({"shortName": "Microsoft"})
        )
        conn, _ = fake_conn()

        with (
            patch.object(sys, "argv", ["prog", "--data-dir", str(self.data_dir)]),
            patch.object(loader, "get_conn", return_value=conn),
            patch("builtins.print") as output,
        ):
            self.assertEqual(loader.main(), 0)

        self.assertEqual(conn.commit.call_count, 2)
        conn.rollback.assert_not_called()
        conn.close.assert_called_once_with()
        output.assert_called_with("Done. Loaded 2 fundamental snapshots.")

    def test_bad_file_rolls_back_and_continues(self):
        (self.data_dir / "AAPL_fundamentals.json").write_text(
            json.dumps({"shortName": "Apple Inc."})
        )
        (self.data_dir / "BAD_fundamentals.json").write_text("{not json")
        conn, _ = fake_conn()

        with (
            patch.object(sys, "argv", ["prog", "--data-dir", str(self.data_dir)]),
            patch.object(loader, "get_conn", return_value=conn),
            patch("builtins.print") as output,
        ):
            self.assertEqual(loader.main(), 0)

        conn.commit.assert_called_once_with()
        conn.rollback.assert_called_once_with()
        conn.close.assert_called_once_with()
        printed = [call.args[0] for call in output.call_args_list]
        self.assertTrue(
            any("Error loading BAD_fundamentals.json" in line for line in printed)
        )
        self.assertIn("Done. Loaded 1 fundamental snapshots.", printed)


if __name__ == "__main__":
    unittest.main()
