"""Tests for db_timescale.py with mocked TimescaleDB connection."""

import unittest
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


class TestDbTimescale(unittest.TestCase):
    """Tests for TimescaleDB helper functions."""

    def _mock_conn(self):
        return MagicMock()

    def test_get_ticker_date_range_returns_tuple(self):
        from db_timescale import get_ticker_date_range

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchone.return_value = (
            datetime(2020, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, tzinfo=UTC),
        )

        result = get_ticker_date_range(mock_conn, "AAPL")
        self.assertIsInstance(result, tuple)
        self.assertEqual(result[0], datetime(2020, 1, 1, tzinfo=UTC))
        self.assertEqual(result[1], datetime(2024, 1, 1, tzinfo=UTC))

    def test_get_ticker_date_range_none_values(self):
        from db_timescale import get_ticker_date_range

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchone.return_value = (None, None)

        result = get_ticker_date_range(mock_conn, "INVALID")
        self.assertEqual(result, (None, None))

    def test_insert_price_history_rows_empty(self):
        from db_timescale import insert_price_history_rows

        mock_conn = self._mock_conn()
        result = insert_price_history_rows(mock_conn, [])
        self.assertEqual(result, 0)

    def test_execute_values_delegates_to_extras(self):
        import db_timescale

        fake_execute = MagicMock(return_value="inserted")
        fake_extras = SimpleNamespace(execute_values=fake_execute)

        with patch.dict(db_timescale.__dict__, {"extras": fake_extras}):
            result = db_timescale.execute_values(
                "cursor", "INSERT %s", [("AAPL",)], page_size=250
            )

        self.assertEqual(result, "inserted")
        fake_execute.assert_called_once_with(
            "cursor", "INSERT %s", [("AAPL",)], page_size=250
        )

    def test_insert_price_history_rows_success(self):
        from db_timescale import insert_price_history_rows

        mock_conn = self._mock_conn()
        result = insert_price_history_rows(mock_conn, [])
        self.assertEqual(result, 0)

    def test_insert_price_history_rows_with_rows(self):
        from db_timescale import insert_price_history_rows

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        rows = [
            (
                "AAPL",
                datetime(2024, 1, 2, tzinfo=UTC),
                100.0,
                105.0,
                99.0,
                103.0,
                1000,
                0.0,
                0.0,
            ),
            (
                "MSFT",
                datetime(2024, 1, 2, tzinfo=UTC),
                200.0,
                205.0,
                199.0,
                203.0,
                2000,
                0.0,
                0.0,
            ),
        ]

        with patch("db_timescale.execute_values") as execute_values_mock:
            count = insert_price_history_rows(mock_conn, iter(rows))

        self.assertEqual(count, 2)
        execute_values_mock.assert_called_once()
        args, kwargs = execute_values_mock.call_args
        self.assertIs(args[0], mock_cursor)
        self.assertIn("ON CONFLICT (ticker, date) DO NOTHING", args[1])
        self.assertEqual(args[2], rows)
        self.assertEqual(kwargs["page_size"], 1000)

    def test_fetch_price_history_basic(self):
        from db_timescale import fetch_price_history

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        mock_row = MagicMock()
        mock_row.__getitem__ = lambda self, key: {
            "date": datetime(2024, 1, 1, tzinfo=UTC),
            "open": 100.0,
            "high": 105.0,
            "low": 99.0,
            "close": 103.0,
            "volume": 1000000,
            "dividends": 0.0,
            "stock_splits": 0.0,
        }[key]

        mock_cursor.fetchall.return_value = [mock_row]

        result = fetch_price_history(mock_conn, "AAPL")
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["Close"], 103.0)
        self.assertEqual(result[0]["Volume"], 1000000)

    def test_fetch_price_history_with_limit(self):
        from db_timescale import fetch_price_history

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = []

        result = fetch_price_history(mock_conn, "AAPL", limit=10)
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 0)

    def test_fetch_price_history_with_since_days(self):
        from db_timescale import fetch_price_history

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = []

        result = fetch_price_history(mock_conn, "AAPL", since_days=30)
        self.assertIsInstance(result, list)

    def test_fetch_price_history_bulk_empty_tickers(self):
        from db_timescale import fetch_price_history_bulk

        mock_conn = self._mock_conn()
        self.assertEqual(fetch_price_history_bulk(mock_conn, []), {})
        self.assertEqual(fetch_price_history_bulk(mock_conn, ["", None, "  "]), {})

    def test_fetch_price_history_bulk_groups_and_orders_per_ticker(self):
        from db_timescale import fetch_price_history_bulk

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = [
            {
                "ticker": "aapl",
                "date": datetime(2024, 1, 2, tzinfo=UTC),
                "open": 101.0,
                "high": 102.0,
                "low": 100.0,
                "close": 101.5,
                "volume": 1000,
                "dividends": 0.0,
                "stock_splits": 0.0,
            },
            {
                "ticker": "MSFT",
                "date": datetime(2024, 1, 2, tzinfo=UTC),
                "open": 201.0,
                "high": 202.0,
                "low": 200.0,
                "close": 201.5,
                "volume": 2000,
                "dividends": 0.0,
                "stock_splits": 0.0,
            },
            {
                "ticker": "AAPL",
                "date": datetime(2024, 1, 1, tzinfo=UTC),
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 900,
                "dividends": 0.0,
                "stock_splits": 0.0,
            },
        ]

        result = fetch_price_history_bulk(
            mock_conn, ["MSFT", "aapl", "AAPL"], limit=121
        )

        self.assertEqual(set(result), {"AAPL", "MSFT"})
        self.assertEqual(
            [row["Date"] for row in result["AAPL"]],
            ["2024-01-01T00:00:00+00:00", "2024-01-02T00:00:00+00:00"],
        )
        self.assertEqual(result["AAPL"][-1]["Close"], 101.5)
        self.assertEqual(result["MSFT"][0]["Close"], 201.5)
        sql, params = mock_cursor.execute.call_args.args
        self.assertIn("ROW_NUMBER() OVER", sql)
        self.assertIn("PARTITION BY ticker", sql)
        self.assertEqual(params, [["AAPL", "MSFT"], 121])

    def test_fetch_price_history_bulk_without_limit(self):
        from db_timescale import fetch_price_history_bulk

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = []

        self.assertEqual(fetch_price_history_bulk(mock_conn, ["AAPL"]), {})
        sql, params = mock_cursor.execute.call_args.args
        self.assertNotIn("ROW_NUMBER", sql)
        self.assertEqual(params, [["AAPL"]])

    def test_fetch_latest_fundamentals_not_found(self):
        from db_timescale import fetch_latest_fundamentals

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchone.return_value = None

        result = fetch_latest_fundamentals(mock_conn, "INVALID_TICKER")
        self.assertIsNone(result)

    def test_fetch_latest_fundamentals_serializes_dates(self):
        from db_timescale import fetch_latest_fundamentals

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchone.return_value = {
            "ticker": "AAPL",
            "fetched_at": datetime(2024, 1, 2, 3, 4, tzinfo=UTC),
            "ex_dividend_date": date(2024, 2, 1),
            "market_cap": 1_000_000,
        }

        result = fetch_latest_fundamentals(mock_conn, "aapl")

        self.assertIsInstance(result, dict)
        self.assertEqual(result["fetched_at"], "2024-01-02T03:04:00+00:00")
        self.assertEqual(result["ex_dividend_date"], "2024-02-01")
        self.assertEqual(result["market_cap"], 1_000_000)
        self.assertEqual(mock_cursor.execute.call_args.args[1], ("aapl",))

    def test_fetch_latest_fundamentals_keeps_null_dates(self):
        from db_timescale import fetch_latest_fundamentals

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchone.return_value = {
            "ticker": "AAPL",
            "fetched_at": None,
            "ex_dividend_date": None,
        }

        result = fetch_latest_fundamentals(mock_conn, "AAPL")

        self.assertIsNone(result["fetched_at"])
        self.assertIsNone(result["ex_dividend_date"])

    def test_fetch_latest_fundamentals_bulk_with_none_tickers(self):
        from db_timescale import fetch_latest_fundamentals_bulk

        mock_conn = self._mock_conn()
        result = fetch_latest_fundamentals_bulk(mock_conn, [None, "", "  "])
        self.assertEqual(result, {})

    def test_fetch_latest_fundamentals_bulk_empty(self):
        from db_timescale import fetch_latest_fundamentals_bulk

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = []

        result = fetch_latest_fundamentals_bulk(mock_conn, [])
        self.assertEqual(result, {})

        result = fetch_latest_fundamentals_bulk(mock_conn, ["", None, "  "])
        self.assertEqual(result, {})

    def test_fetch_latest_fundamentals_bulk_normalizes_rows(self):
        from db_timescale import fetch_latest_fundamentals_bulk

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = [
            {
                "ticker": "aapl",
                "fetched_at": datetime(2024, 1, 2, 3, 4, tzinfo=UTC),
                "ex_dividend_date": None,
                "pe_ratio": 30.0,
            },
            {
                "ticker": "MSFT",
                "fetched_at": datetime(2024, 1, 3, 5, 6, tzinfo=UTC),
                "ex_dividend_date": date(2024, 2, 1),
                "pe_ratio": 35.0,
            },
            {"ticker": None, "fetched_at": None, "ex_dividend_date": None},
            {"ticker": "", "fetched_at": None, "ex_dividend_date": None},
        ]

        result = fetch_latest_fundamentals_bulk(
            mock_conn, ["aapl", "AAPL", "msft", None, ""]
        )

        self.assertEqual(set(result), {"AAPL", "MSFT"})
        self.assertEqual(result["AAPL"]["fetched_at"], "2024-01-02T03:04:00+00:00")
        self.assertIsNone(result["AAPL"]["ex_dividend_date"])
        self.assertEqual(result["MSFT"]["fetched_at"], "2024-01-03T05:06:00+00:00")
        self.assertEqual(result["MSFT"]["ex_dividend_date"], "2024-02-01")
        sql, params = mock_cursor.execute.call_args.args
        self.assertIn("DISTINCT ON (ticker)", sql)
        self.assertEqual(params, (["AAPL", "MSFT"],))

    def test_list_fundamental_tickers(self):
        from db_timescale import list_fundamental_tickers

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = [("AAPL",), ("MSFT",), ("GOOGL",)]

        result = list_fundamental_tickers(mock_conn)
        self.assertEqual(result, ["AAPL", "MSFT", "GOOGL"])

    def test_fetch_related_fundamentals_projects_only_scoring_fields(self):
        from db_timescale import fetch_related_fundamentals

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = [
            {
                "ticker": "AAPL",
                "short_name": "Apple Inc.",
                "current_price": 100.0,
                "raw_info": {
                    "shortName": "Apple Inc.",
                    "currentPrice": 100.0,
                    "averageVolume": 1000,
                },
            }
        ]

        result = fetch_related_fundamentals(mock_conn)

        self.assertEqual(
            result,
            [
                {
                    "ticker": "AAPL",
                    "short_name": "Apple Inc.",
                    "current_price": 100.0,
                    "raw_info": {
                        "shortName": "Apple Inc.",
                        "currentPrice": 100.0,
                        "averageVolume": 1000,
                    },
                }
            ],
        )
        sql = mock_cursor.execute.call_args.args[0]
        self.assertIn("DISTINCT ON (ticker)", sql)
        self.assertIn("jsonb_build_object", sql)
        self.assertIn("'averageVolume'", sql)
        self.assertNotIn("SELECT DISTINCT ON (ticker) *", sql)

    def test_fetch_technical_indicators_basic(self):
        from db_timescale import fetch_technical_indicators

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        mock_row = MagicMock()
        mock_row.__getitem__ = lambda self, key: {
            "date": datetime(2024, 1, 1, tzinfo=UTC),
            "sma_20": 150.0,
            "sma_50": 145.0,
            "rsi_14": 55.0,
            "macd": 2.5,
            "macd_signal": 2.0,
            "macd_histogram": 0.5,
            "bb_upper": 160.0,
            "bb_middle": 150.0,
            "bb_lower": 140.0,
            "volume_avg_20": 1000000.0,
            "volume_ratio": 1.2,
        }[key]

        mock_cursor.fetchall.return_value = [mock_row]

        result = fetch_technical_indicators(mock_conn, "AAPL")
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["rsi_14"], 55.0)
        self.assertEqual(result[0]["sma_20"], 150.0)

    def test_fetch_technical_indicators_with_limit(self):
        from db_timescale import fetch_technical_indicators

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = []

        result = fetch_technical_indicators(mock_conn, "AAPL", limit=5)
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 0)

    def test_fetch_latest_technical_indicators_found(self):
        from db_timescale import fetch_latest_technical_indicators

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        mock_row = MagicMock()
        mock_row.__getitem__ = lambda self, key: {
            "date": datetime(2024, 1, 1, tzinfo=UTC),
            "sma_20": 150.0,
            "sma_50": 145.0,
            "rsi_14": 55.0,
            "macd": 2.5,
            "macd_signal": 2.0,
            "macd_histogram": 0.5,
            "bb_upper": 160.0,
            "bb_middle": 150.0,
            "bb_lower": 140.0,
            "volume_avg_20": 1000000.0,
            "volume_ratio": 1.2,
        }[key]

        mock_cursor.fetchall.return_value = [mock_row]

        result = fetch_latest_technical_indicators(mock_conn, "AAPL")
        self.assertIsInstance(result, dict)
        self.assertEqual(result["rsi_14"], 55.0)

    def test_fetch_latest_technical_indicators_not_found(self):
        from db_timescale import fetch_latest_technical_indicators

        mock_conn = self._mock_conn()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchall.return_value = []

        result = fetch_latest_technical_indicators(mock_conn, "INVALID")
        self.assertIsNone(result)


class TestDbTimescaleEdgeCases(unittest.TestCase):
    """Edge cases for db_timescale.py missing configuration and query paths."""

    def _mock_conn(self):
        return MagicMock()

    def _cursor_for(self, mock_conn, rows=None, row=None):
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        if rows is not None:
            mock_cursor.fetchall.return_value = rows
        if row is not None:
            mock_cursor.fetchone.return_value = row
        return mock_cursor

    def _price_row(self, day):
        return {
            "date": datetime(2024, 1, day, tzinfo=UTC),
            "open": 100.0,
            "high": 105.0,
            "low": 99.0,
            "close": 103.0,
            "volume": 1000,
            "dividends": 0.0,
            "stock_splits": 0.0,
        }

    def _indicator_row(self, day):
        return {
            "date": datetime(2024, 1, day, tzinfo=UTC),
            "sma_20": 150.0,
            "sma_50": 145.0,
            "rsi_14": 55.0,
            "macd": 2.5,
            "macd_signal": 2.0,
            "macd_histogram": 0.5,
            "bb_upper": 160.0,
            "bb_middle": 150.0,
            "bb_lower": 140.0,
            "volume_avg_20": 1000000.0,
            "volume_ratio": 1.2,
        }

    def test_is_configured_false_when_all_pg_env_vars_empty(self):
        import os

        import db_timescale

        empty_env = {name: "" for name in db_timescale.PG_ENV_VARS}
        with patch.dict(os.environ, empty_env):
            self.assertFalse(db_timescale.is_configured())

    def test_is_configured_true_when_any_pg_env_var_set(self):
        import os

        import db_timescale

        with patch.dict(os.environ, {"PGUSER": "oobir"}):
            self.assertTrue(db_timescale.is_configured())

    def test_get_conn_defaults_without_connect_timeout(self):
        import os

        import db_timescale

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("db_timescale.runtime_env.resolve_pg_password", return_value="pw"),
            patch("db_timescale.psycopg2.connect") as mock_connect,
        ):
            db_timescale.get_conn()

        kwargs = mock_connect.call_args.kwargs
        self.assertEqual(kwargs["host"], "localhost")
        self.assertEqual(kwargs["port"], 5432)
        self.assertEqual(kwargs["dbname"], "oobir")
        self.assertEqual(kwargs["user"], "oobir")
        self.assertEqual(kwargs["password"], "pw")
        self.assertNotIn("connect_timeout", kwargs)

    def test_get_conn_uses_env_overrides_and_timeout(self):
        import os

        import db_timescale

        env = {
            "PGHOST": "db.internal",
            "PGPORT": "6543",
            "PGDATABASE": "prices",
            "PGUSER": "reader",
        }
        with (
            patch.dict(os.environ, env),
            patch("db_timescale.runtime_env.resolve_pg_password", return_value="pw"),
            patch("db_timescale.psycopg2.connect") as mock_connect,
        ):
            db_timescale.get_conn(connect_timeout=5)

        kwargs = mock_connect.call_args.kwargs
        self.assertEqual(kwargs["host"], "db.internal")
        self.assertEqual(kwargs["port"], 6543)
        self.assertEqual(kwargs["dbname"], "prices")
        self.assertEqual(kwargs["user"], "reader")
        self.assertEqual(kwargs["connect_timeout"], 5)

    def test_check_health_degraded_when_query_fails_and_closes_conn(self):
        import db_timescale

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        mock_cursor.execute.side_effect = RuntimeError("query failed")

        with (
            patch("db_timescale.is_configured", return_value=True),
            patch("db_timescale.get_conn", return_value=mock_conn),
        ):
            result = db_timescale.check_health()

        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["error"], "database health check failed")
        mock_conn.close.assert_called_once()

    def test_fetch_price_history_since_days_and_limit_build_params(self):
        from datetime import timedelta

        from db_timescale import fetch_price_history

        mock_conn = self._mock_conn()
        mock_cursor = self._cursor_for(mock_conn, rows=[])

        before = datetime.now(UTC)
        fetch_price_history(mock_conn, "AAPL", limit=5, since_days=30)
        after = datetime.now(UTC)

        sql, params = mock_cursor.execute.call_args.args
        self.assertIn("date >= %s", sql)
        self.assertIn("LIMIT %s", sql)
        self.assertEqual(params[0], "AAPL")
        self.assertIsInstance(params[1], datetime)
        self.assertEqual(params[2], 5)
        self.assertGreaterEqual(params[1], before - timedelta(days=30))
        self.assertLessEqual(params[1], after - timedelta(days=30))

    def test_fetch_price_history_returns_rows_oldest_first(self):
        from db_timescale import fetch_price_history

        mock_conn = self._mock_conn()
        self._cursor_for(
            mock_conn,
            rows=[self._price_row(2), self._price_row(1)],
        )

        result = fetch_price_history(mock_conn, "AAPL")

        self.assertEqual(
            [row["Date"] for row in result],
            ["2024-01-01T00:00:00+00:00", "2024-01-02T00:00:00+00:00"],
        )

    def test_fetch_related_fundamentals_empty_result(self):
        from db_timescale import fetch_related_fundamentals

        mock_conn = self._mock_conn()
        self._cursor_for(mock_conn, rows=[])

        self.assertEqual(fetch_related_fundamentals(mock_conn), [])

    def test_list_fundamental_tickers_empty_result(self):
        from db_timescale import list_fundamental_tickers

        mock_conn = self._mock_conn()
        self._cursor_for(mock_conn, rows=[])

        self.assertEqual(list_fundamental_tickers(mock_conn), [])

    def test_fetch_latest_fundamentals_bulk_skips_rows_without_ticker(self):
        from db_timescale import fetch_latest_fundamentals_bulk

        mock_conn = self._mock_conn()
        mock_cursor = self._cursor_for(
            mock_conn,
            rows=[
                {"fetched_at": None, "ex_dividend_date": None},
                {"ticker": "", "fetched_at": None, "ex_dividend_date": None},
            ],
        )

        result = fetch_latest_fundamentals_bulk(mock_conn, ["AAPL"])

        self.assertEqual(result, {})
        mock_cursor.fetchall.assert_called_once()

    def test_fetch_technical_indicators_limit_appends_param(self):
        from db_timescale import fetch_technical_indicators

        mock_conn = self._mock_conn()
        mock_cursor = self._cursor_for(mock_conn, rows=[])

        fetch_technical_indicators(mock_conn, "AAPL", limit=3)

        sql, params = mock_cursor.execute.call_args.args
        self.assertIn("LIMIT %s", sql)
        self.assertEqual(params, ["AAPL", 3])

    def test_fetch_technical_indicators_returns_rows_oldest_first(self):
        from db_timescale import fetch_technical_indicators

        mock_conn = self._mock_conn()
        self._cursor_for(
            mock_conn,
            rows=[self._indicator_row(2), self._indicator_row(1)],
        )

        result = fetch_technical_indicators(mock_conn, "AAPL")

        self.assertEqual(
            [row["date"] for row in result],
            ["2024-01-01T00:00:00+00:00", "2024-01-02T00:00:00+00:00"],
        )


if __name__ == "__main__":
    unittest.main()
