"""Offline unit tests for scripts/daily_sync.py.

Database connections and yfinance calls are mocked so the daily sync helpers
can be exercised deterministically without a live TimescaleDB or network.
"""

import io
import json
import math
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing, redirect_stdout
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pandas as pd
from psycopg2 import sql as pg_sql
from psycopg2.extras import Json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import daily_sync as sync

FIXED_NOW = datetime(2024, 1, 5, 12, 0, tzinfo=UTC)


class FixedDateTime(datetime):
    """Drop-in replacement for the module datetime with a frozen clock."""

    @classmethod
    def now(cls, tz=None):
        return FIXED_NOW if tz is None else FIXED_NOW.astimezone(tz)


_UNSET = object()


def mock_conn(fetchall=_UNSET, fetchone=_UNSET):
    """Return a mocked connection whose cursor is usable as a context manager."""
    conn = MagicMock()
    cursor = MagicMock()
    conn.cursor.return_value.__enter__ = MagicMock(return_value=cursor)
    conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
    if fetchall is not _UNSET:
        cursor.fetchall.return_value = fetchall
    if fetchone is not _UNSET:
        cursor.fetchone.return_value = fetchone
    return conn, cursor


def price_history(rows=2):
    """Build a small yfinance-shaped DataFrame with a timezone-aware index."""
    dates = pd.to_datetime([f"2024-01-0{day}" for day in range(2, rows + 2)], utc=True)
    return pd.DataFrame(
        {
            "Open": [100.0 + i for i in range(rows)],
            "High": [102.0 + i for i in range(rows)],
            "Low": [99.0 + i for i in range(rows)],
            "Close": [101.0 + i for i in range(rows)],
            "Volume": [1000 * (i + 1) for i in range(rows)],
            "Dividends": [0.0] * rows,
            "Stock Splits": [0.0] * rows,
        },
        index=dates,
    )


def price_rows(count):
    """Build TimescaleDB-shaped price rows for indicator recomputation."""
    start = datetime(2024, 1, 1, tzinfo=UTC)
    return [
        {"date": start + timedelta(days=i), "close": 100.0 + i, "volume": 1000 + i}
        for i in range(count)
    ]


def sync_price_frame(count):
    """Build a deterministic yfinance-shaped frame of any length."""
    dates = pd.date_range("2024-01-01", periods=count, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "Open": [100.0 + i for i in range(count)],
            "High": [102.0 + i for i in range(count)],
            "Low": [99.0 + i for i in range(count)],
            "Close": [101.0 + i for i in range(count)],
            "Volume": [1000 * (i + 1) for i in range(count)],
            "Dividends": [0.0] * count,
            "Stock Splits": [0.0] * count,
        },
        index=dates,
    )


_SYNC_SCHEMA = """
CREATE TABLE price_history (
    ticker TEXT NOT NULL,
    date TIMESTAMP NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume INTEGER,
    dividends REAL,
    stock_splits REAL,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE fundamentals (
    ticker TEXT NOT NULL,
    fetched_at TIMESTAMP NOT NULL,
    short_name TEXT,
    long_name TEXT,
    sector TEXT,
    industry TEXT,
    exchange TEXT,
    currency TEXT,
    market_cap INTEGER,
    enterprise_value INTEGER,
    trailing_pe REAL,
    forward_pe REAL,
    peg_ratio REAL,
    price_to_book REAL,
    price_to_sales REAL,
    enterprise_to_ebitda REAL,
    trailing_eps REAL,
    forward_eps REAL,
    profit_margins REAL,
    operating_margins REAL,
    gross_margins REAL,
    return_on_equity REAL,
    return_on_assets REAL,
    total_revenue INTEGER,
    revenue_per_share REAL,
    revenue_growth REAL,
    earnings_growth REAL,
    ebitda INTEGER,
    net_income INTEGER,
    free_cashflow INTEGER,
    operating_cashflow INTEGER,
    total_cash INTEGER,
    total_debt INTEGER,
    total_assets INTEGER,
    book_value REAL,
    current_ratio REAL,
    debt_to_equity REAL,
    dividend_yield REAL,
    dividend_rate REAL,
    payout_ratio REAL,
    ex_dividend_date TIMESTAMP,
    current_price REAL,
    previous_close REAL,
    fifty_two_week_high REAL,
    fifty_two_week_low REAL,
    fifty_day_average REAL,
    two_hundred_day_average REAL,
    target_high_price REAL,
    target_low_price REAL,
    target_mean_price REAL,
    target_median_price REAL,
    recommendation_key TEXT,
    number_of_analyst_opinions INTEGER,
    raw_info TEXT,
    PRIMARY KEY (ticker, fetched_at)
);
CREATE TABLE technical_indicators (
    ticker TEXT NOT NULL,
    date TIMESTAMP NOT NULL,
    sma_20 REAL,
    sma_50 REAL,
    rsi_14 REAL,
    macd REAL,
    macd_signal REAL,
    macd_histogram REAL,
    bb_upper REAL,
    bb_middle REAL,
    bb_lower REAL,
    volume_avg_20 REAL,
    volume_ratio REAL,
    PRIMARY KEY (ticker, date)
);
"""


def _render_sql(node):
    """Render psycopg2.sql nodes as portable ``%s``-placeholder SQL."""
    if isinstance(node, pg_sql.Composed):
        return "".join(_render_sql(child) for child in node._wrapped)
    if isinstance(node, pg_sql.SQL):
        return node._wrapped
    if isinstance(node, pg_sql.Identifier):
        return ".".join('"' + part.replace('"', '""') + '"' for part in node._wrapped)
    if isinstance(node, pg_sql.Placeholder):
        return "%s" if node._wrapped is None else f"%({node._wrapped})s"
    raise TypeError(f"unsupported psycopg2.sql node: {type(node)!r}")


def _normalize_value(value):
    if isinstance(value, Json):
        return json.dumps(value.adapted)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    return value


def _restore_value(column, value):
    if isinstance(value, str) and (
        "date" in (column or "").lower() or (value.endswith("+00:00") and "T" in value)
    ):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return value


class _SQLiteCursor:
    def __init__(self, connection, dict_rows=False):
        self._cursor = connection._connection.cursor()
        self._dict_rows = dict_rows

    def __enter__(self):
        return self

    def __exit__(self, *_exc_info):
        self.close()
        return False

    def close(self):
        self._cursor.close()

    def execute(self, query, params=None):
        if not isinstance(query, str):
            query = _render_sql(query)
        query = query.replace("%s", "?")
        if params is None:
            self._cursor.execute(query)
        else:
            self._cursor.execute(
                query, tuple(_normalize_value(value) for value in params)
            )
        return self

    def executemany(self, query, rows):
        self._cursor.executemany(
            query,
            [tuple(_normalize_value(value) for value in row) for row in rows],
        )

    def _row(self, row):
        if row is None:
            return None
        columns = [description[0] for description in self._cursor.description or ()]
        values = [
            _restore_value(column, value)
            for column, value in zip(columns, row, strict=False)
        ]
        if self._dict_rows:
            return dict(zip(columns, values, strict=False))
        return tuple(values)

    def fetchone(self):
        return self._row(self._cursor.fetchone())

    def fetchall(self):
        return [self._row(row) for row in self._cursor.fetchall()]


class _SQLiteConnection:
    """Small psycopg2-shaped connection backed by a temp SQLite file."""

    def __init__(self, path):
        self._connection = sqlite3.connect(path)

    def cursor(self, cursor_factory=None):
        return _SQLiteCursor(self, dict_rows=cursor_factory is not None)

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def _fake_execute_values(cursor, query, rows, page_size=1000):
    del page_size
    placeholders = ", ".join("?" for _ in rows[0])
    cursor.executemany(query.replace("VALUES %s", f"VALUES ({placeholders})"), rows)


def _create_sync_schema(path):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(_SYNC_SCHEMA)


class _StubTicker:
    def __init__(self, symbol, history, info):
        self.symbol = symbol
        self._history = history
        self._info = info

    def history(self, **_kwargs):
        if isinstance(self._history, Exception):
            raise self._history
        return self._history

    @property
    def info(self):
        if isinstance(self._info, Exception):
            raise self._info
        return dict(self._info)


def _download_shim(ticker_factory):
    """Adapt a ``Ticker`` stub factory to the ``yfinance.download`` API."""

    def download(tickers, **_kwargs):
        symbols = [tickers] if isinstance(tickers, str) else list(tickers)
        frames = {
            symbol: ticker_factory(symbol).history(**_kwargs) for symbol in symbols
        }
        return pd.concat(frames, axis=1, keys=symbols)

    return download


def _run_batch_per_ticker(
    conn, batch, last_dates, *, preload_tickers=(), initial_period="max"
):
    """Batch shim that keeps tests asserting the per-ticker public function."""
    inserted = {}
    errors = {}
    preload_set = set(preload_tickers)
    for ticker in batch:
        kwargs = {"last_date": last_dates.get(ticker)}
        if ticker in preload_set:
            kwargs["initial_period"] = initial_period
        try:
            inserted[ticker] = sync.sync_prices(conn, ticker, **kwargs)
        except Exception as exc:  # pylint: disable=broad-except
            errors[ticker] = str(exc)
            inserted[ticker] = 0
            conn.rollback()
    return inserted, errors


def run_sync_entrypoint(database_path, argv, ticker_factory):
    """Run ``daily_sync.main`` against SQLite with stubbed yfinance."""
    with tempfile.TemporaryDirectory() as lock_dir:
        conn = _SQLiteConnection(database_path)
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("OOBIR_")
        }
        env["OOBIR_SYNC_LOCK"] = os.path.join(lock_dir, "sync.lock")
        env["OOBIR_SYNC_BATCH_PAUSE"] = "0"
        env["OOBIR_SP500_PRELOAD"] = "0"
        try:
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(sync, "get_conn", return_value=conn),
                patch.object(sync.yf, "Ticker", side_effect=ticker_factory),
                patch.object(
                    sync.yf, "download", side_effect=_download_shim(ticker_factory)
                ),
                patch.object(sync, "datetime", FixedDateTime),
                patch.object(sync, "execute_values", side_effect=_fake_execute_values),
                patch.object(
                    pg_sql.Composed,
                    "as_string",
                    new=lambda node, _context: _render_sql(node),
                ),
                patch("sys.argv", argv),
            ):
                return sync.main()
        finally:
            conn.close()


def sync_table_counts(database_path):
    """Return row counts for the three daily-sync tables."""
    with closing(sqlite3.connect(database_path)) as connection:
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("price_history", "fundamentals", "technical_indicators")
        }


class TestConnectionHelpers(unittest.TestCase):
    def test_get_conn_uses_defaults(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(sync.psycopg2, "connect") as connect,
        ):
            sync.get_conn()
        connect.assert_called_once_with(
            host="localhost",
            port=5432,
            dbname="oobir",
            user="oobir",
            password="oobir",
        )

    def test_get_conn_reads_environment(self):
        env = {
            "PGHOST": "timescale",
            "PGPORT": "6543",
            "PGDATABASE": "oobir_test",
            "PGUSER": "tester",
            "PGPASSWORD": "not-a-real-secret",
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(sync.psycopg2, "connect") as connect,
        ):
            sync.get_conn()
        connect.assert_called_once_with(
            host="timescale",
            port=6543,
            dbname="oobir_test",
            user="tester",
            password="not-a-real-secret",
        )

    def test_get_tracked_tickers(self):
        conn, cursor = mock_conn(fetchall=[("AAPL",), ("MSFT",)])
        self.assertEqual(sync.get_tracked_tickers(conn), ["AAPL", "MSFT"])
        statement = cursor.execute.call_args.args[0]
        self.assertIn("price_history", statement)
        self.assertIn("fundamentals", statement)

    def test_get_last_date(self):
        last_date = datetime(2024, 1, 2, tzinfo=UTC)
        conn, cursor = mock_conn(fetchone=(last_date,))
        self.assertEqual(sync.get_last_date(conn, "AAPL"), last_date)
        self.assertEqual(cursor.execute.call_args.args[1], ("AAPL",))

    def test_get_last_date_without_history(self):
        conn, _ = mock_conn(fetchone=None)
        self.assertIsNone(sync.get_last_date(conn, "AAPL"))

    def test_get_last_dates_fetches_many_tickers_in_one_query(self):
        last_date = datetime(2024, 1, 2, tzinfo=UTC)
        conn, cursor = mock_conn(fetchall=[("AAPL", last_date), ("MSFT", last_date)])
        tickers = [f"T{index:03d}" for index in range(500)]

        result = sync.get_last_dates(conn, tickers)

        cursor.execute.assert_called_once()
        statement, params = cursor.execute.call_args.args
        self.assertIn("GROUP BY ticker", statement)
        self.assertEqual(len(params), 500)
        self.assertNotIn("ANY", statement)
        self.assertEqual(result, {"AAPL": last_date, "MSFT": last_date})

    def test_get_last_dates_ignores_blank_tickers(self):
        conn, cursor = mock_conn(fetchall=[])
        self.assertEqual(sync.get_last_dates(conn, ["", "AAPL"]), {})
        self.assertEqual(cursor.execute.call_args.args[1], ("AAPL",))

    def test_get_last_dates_without_tickers_skips_query(self):
        conn, cursor = mock_conn()
        self.assertEqual(sync.get_last_dates(conn, []), {})
        cursor.execute.assert_not_called()


class TestSyncPrices(unittest.TestCase):
    def test_prefetched_last_date_skips_per_ticker_lookup(self):
        conn, _ = mock_conn()
        ticker = MagicMock()
        ticker.history.return_value = price_history(1)
        last_date = datetime(2024, 1, 3, tzinfo=UTC)
        with (
            patch.object(sync, "get_last_date") as get_last_date,
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "Ticker", return_value=ticker),
            patch.object(sync, "execute_values"),
        ):
            self.assertEqual(sync.sync_prices(conn, "MSFT", last_date=last_date), 1)
        get_last_date.assert_not_called()
        ticker.history.assert_called_once_with(start="2024-01-04", end="2024-01-06")

    def test_explicit_none_last_date_skips_per_ticker_lookup(self):
        conn, _ = mock_conn()
        ticker = MagicMock()
        ticker.history.return_value = price_history(2)
        with (
            patch.object(sync, "get_last_date") as get_last_date,
            patch.object(sync.yf, "Ticker", return_value=ticker),
            patch.object(sync, "execute_values"),
        ):
            self.assertEqual(sync.sync_prices(conn, "AAPL", last_date=None), 2)
        get_last_date.assert_not_called()
        ticker.history.assert_called_once_with(period="max")

    def test_full_history_when_no_prices_stored(self):
        conn, _ = mock_conn()
        ticker = MagicMock()
        ticker.history.return_value = price_history(2)
        with (
            patch.object(sync, "get_last_date", return_value=None),
            patch.object(sync.yf, "Ticker", return_value=ticker) as yf_ticker,
            patch.object(sync, "execute_values") as execute_values,
        ):
            result = sync.sync_prices(conn, "AAPL")

        self.assertEqual(result, 2)
        yf_ticker.assert_called_once_with("AAPL")
        ticker.history.assert_called_once_with(period="max")
        statement, rows = execute_values.call_args.args[1:3]
        self.assertIn("ON CONFLICT", statement)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], "AAPL")
        self.assertEqual(rows[0][1], datetime(2024, 1, 2, tzinfo=UTC))
        self.assertEqual(rows[0][4], 99.0)
        self.assertEqual(rows[0][6], 1000)
        conn.commit.assert_called_once()

    def test_price_rows_never_emit_non_finite_prices(self):
        history = sync_price_frame(3)
        history.loc[history.index[0], "Close"] = float("inf")
        history.loc[history.index[1], "Open"] = float("nan")
        history.loc[history.index[2], "High"] = None

        rows = sync._price_rows("AAPL", history)

        self.assertEqual(rows, [])

    def test_incremental_fetch_starts_day_after_last_date(self):
        conn, _ = mock_conn()
        ticker = MagicMock()
        ticker.history.return_value = price_history(1)
        # Rows stored at 00:00 UTC keep their UTC date: the start is Jan 4,
        # not Jan 3 as it would be after converting to US Eastern time.
        last_date = datetime(2024, 1, 3, tzinfo=UTC)
        with (
            patch.object(sync, "get_last_date", return_value=last_date),
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "Ticker", return_value=ticker),
            patch.object(sync, "execute_values"),
        ):
            self.assertEqual(sync.sync_prices(conn, "MSFT"), 1)
        ticker.history.assert_called_once_with(start="2024-01-04", end="2024-01-06")

    def test_incremental_fetch_starts_day_after_midnight_eastern_last_date(self):
        conn, _ = mock_conn()
        ticker = MagicMock()
        ticker.history.return_value = price_history(1)
        # Production rows are stored at midnight Eastern (05:00 UTC), which has
        # the same calendar date as the stored timestamp.
        last_date = datetime(2026, 12, 4, 5, 0, tzinfo=UTC)
        now = datetime(2026, 12, 7, 12, 0, tzinfo=sync.MARKET_TIMEZONE)
        with (
            patch.object(sync, "get_last_date", return_value=last_date),
            patch.object(sync, "market_now", return_value=now),
            patch.object(sync.yf, "Ticker", return_value=ticker),
            patch.object(sync, "execute_values"),
        ):
            self.assertEqual(sync.sync_prices(conn, "AAPL"), 1)
        ticker.history.assert_called_once_with(start="2026-12-05", end="2026-12-08")

    def test_incremental_fetch_end_is_eastern_today_plus_one(self):
        conn, _ = mock_conn()
        ticker = MagicMock()
        ticker.history.return_value = price_history(1)
        # 02:00 UTC on Dec 8 is still Dec 7 in US Eastern time, so the
        # exclusive end must be Dec 8, not Dec 9.
        now = datetime(2026, 12, 8, 2, 0, tzinfo=UTC)
        with (
            patch.object(
                sync,
                "get_last_date",
                return_value=datetime(2026, 12, 4, 5, 0, tzinfo=UTC),
            ),
            patch.object(sync, "market_now", return_value=now),
            patch.object(sync.yf, "Ticker", return_value=ticker),
            patch.object(sync, "execute_values"),
        ):
            self.assertEqual(sync.sync_prices(conn, "AAPL"), 1)
        ticker.history.assert_called_once_with(start="2026-12-05", end="2026-12-08")

    def test_friday_last_stored_requests_weekend_and_monday(self):
        conn, _ = mock_conn()
        ticker = MagicMock()
        ticker.history.return_value = price_history(1)
        now = datetime(2026, 12, 7, 12, 0, tzinfo=sync.MARKET_TIMEZONE)
        # Friday Dec 4 2026. In production this is how the daily job stores ET
        # midnight price dates.
        last_date = datetime(2026, 12, 4, 5, 0, tzinfo=UTC)
        with (
            patch.object(sync, "get_last_date", return_value=last_date),
            patch.object(sync, "market_now", return_value=now),
            patch.object(sync.yf, "Ticker", return_value=ticker),
            patch.object(sync, "execute_values"),
        ):
            self.assertEqual(sync.sync_prices(conn, "AAPL"), 1)
        ticker.history.assert_called_once_with(start="2026-12-05", end="2026-12-08")

    def test_last_stored_today_is_skipped(self):
        conn, _ = mock_conn()
        now = datetime(2026, 12, 7, 12, 0, tzinfo=sync.MARKET_TIMEZONE)
        with (
            patch.object(
                sync,
                "get_last_date",
                return_value=datetime(2026, 12, 7, 5, 0, tzinfo=UTC),
            ),
            patch.object(sync, "market_now", return_value=now),
            patch.object(sync.yf, "Ticker") as yf_ticker,
            patch.object(sync, "execute_values") as execute_values,
        ):
            self.assertEqual(sync.sync_prices(conn, "AAPL"), 0)
        yf_ticker.assert_not_called()
        execute_values.assert_not_called()

    def test_aware_last_date_uses_its_own_date_without_conversion(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=sync.MARKET_TIMEZONE)
        cases = {
            # Production style: midnight Eastern is 05:00 UTC, same date.
            "midnight_et_stored_as_05_utc": (
                datetime(2026, 12, 4, 5, 0, tzinfo=UTC),
                "2026-12-05",
            ),
            # 02:00 UTC on Dec 5 is still Dec 4 in US Eastern time, but the
            # stored value's own date is Dec 5, so the start is Dec 6.
            "utc_date_ahead_of_eastern_date": (
                datetime(2026, 12, 5, 2, 0, tzinfo=UTC),
                "2026-12-06",
            ),
        }
        for label, (last_date, expected_start) in cases.items():
            with self.subTest(label=label):
                conn, _ = mock_conn()
                ticker = MagicMock()
                ticker.history.return_value = price_history(1)
                with (
                    patch.object(sync, "get_last_date", return_value=last_date),
                    patch.object(sync, "market_now", return_value=now),
                    patch.object(sync.yf, "Ticker", return_value=ticker),
                    patch.object(sync, "execute_values"),
                ):
                    self.assertEqual(sync.sync_prices(conn, "AAPL"), 1)
                ticker.history.assert_called_once_with(
                    start=expected_start, end="2026-12-08"
                )

    def test_already_current_skips_fetch(self):
        conn, _ = mock_conn()
        with (
            patch.object(sync, "get_last_date", return_value=FIXED_NOW),
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "Ticker") as yf_ticker,
            patch.object(sync, "execute_values") as execute_values,
        ):
            self.assertEqual(sync.sync_prices(conn, "AAPL"), 0)
        yf_ticker.assert_not_called()
        execute_values.assert_not_called()
        conn.commit.assert_not_called()

    def test_empty_or_missing_history_inserts_nothing(self):
        for history in (pd.DataFrame(), None):
            with self.subTest(history=history):
                conn, _ = mock_conn()
                ticker = MagicMock()
                ticker.history.return_value = history
                with (
                    patch.object(sync, "get_last_date", return_value=None),
                    patch.object(sync.yf, "Ticker", return_value=ticker),
                    patch.object(sync, "execute_values") as execute_values,
                ):
                    self.assertEqual(sync.sync_prices(conn, "AAPL"), 0)
                execute_values.assert_not_called()


class TestBatchPriceSync(unittest.TestCase):
    """Deterministic provider/DB call counts for the batched price path."""

    @staticmethod
    def _download_data(tickers, rows=1):
        return pd.concat({ticker: price_history(rows) for ticker in tickers}, axis=1)

    def test_one_download_and_one_insert_for_shared_window(self):
        tickers = ["AAPL", "MSFT", "TSLA", "GOOG", "AMZN"]
        last_date = datetime(2024, 1, 3, tzinfo=UTC)
        data = self._download_data(tickers, rows=2)
        conn, _ = mock_conn()

        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "download", return_value=data) as download,
            patch.object(sync.yf, "Ticker") as ticker,
            patch.object(sync, "execute_values") as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn, tickers, {ticker: last_date for ticker in tickers}
            )

        self.assertEqual(errors, {})
        self.assertEqual(inserted, {ticker: 2 for ticker in tickers})
        # One provider call and one insert replace five of each.
        download.assert_called_once()
        ticker.assert_not_called()
        execute_values.assert_called_once()
        conn.commit.assert_called_once()
        statement, rows = execute_values.call_args.args[1:3]
        self.assertIn("ON CONFLICT", statement)
        self.assertEqual(len(rows), len(tickers) * 2)

    def test_tickers_already_current_skip_all_provider_and_db_calls(self):
        # FixedDateTime is 2024-01-05 12:00 UTC, which is Jan 5 in New York.
        last_date = datetime(2024, 1, 5, tzinfo=UTC)
        conn, _ = mock_conn()

        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "download") as download,
            patch.object(sync, "execute_values") as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn, ["AAPL", "MSFT"], {"AAPL": last_date, "MSFT": last_date}
            )

        self.assertEqual(inserted, {"AAPL": 0, "MSFT": 0})
        self.assertEqual(errors, {})
        download.assert_not_called()
        execute_values.assert_not_called()
        conn.commit.assert_not_called()

    def test_no_history_and_incremental_tickers_share_one_insert(self):
        tickers = ["AAPL", "NEW"]
        data = self._download_data(tickers, rows=1)
        conn, _ = mock_conn()

        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "download", return_value=data) as download,
            patch.object(sync, "execute_values") as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn,
                tickers,
                {"AAPL": datetime(2024, 1, 3, tzinfo=UTC)},
            )

        self.assertEqual(errors, {})
        self.assertEqual(inserted, {"AAPL": 1, "NEW": 1})
        # One incremental window plus one full-history period.
        self.assertEqual(download.call_count, 2)
        self.assertEqual(execute_values.call_count, 1)
        conn.commit.assert_called_once()

    def test_download_failure_falls_back_to_per_ticker_path(self):
        conn, _ = mock_conn()
        last_date = datetime(2024, 1, 3, tzinfo=UTC)

        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(
                sync.yf, "download", side_effect=RuntimeError("provider down")
            ),
            patch.object(sync, "sync_prices", return_value=1) as prices,
            patch.object(sync, "execute_values") as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn, ["AAPL", "MSFT"], {"AAPL": last_date, "MSFT": last_date}
            )

        self.assertEqual(errors, {})
        self.assertEqual(inserted, {"AAPL": 1, "MSFT": 1})
        self.assertEqual(prices.call_count, 2)
        execute_values.assert_not_called()

    def test_insert_failure_falls_back_to_per_ticker_inserts(self):
        tickers = ["AAPL", "MSFT"]
        data = self._download_data(tickers, rows=1)
        conn, _ = mock_conn()
        last_date = datetime(2024, 1, 3, tzinfo=UTC)

        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "download", return_value=data),
            patch.object(
                sync,
                "execute_values",
                side_effect=[RuntimeError("bad batch row"), None, None],
            ) as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn, tickers, {"AAPL": last_date, "MSFT": last_date}
            )

        self.assertEqual(errors, {})
        self.assertEqual(inserted, {"AAPL": 1, "MSFT": 1})
        self.assertEqual(execute_values.call_count, 3)
        self.assertEqual(conn.commit.call_count, 2)
        conn.rollback.assert_called_once()

    def test_foreign_dates_with_zero_actions_insert_no_nan_prices(self):
        tickers = ["AAPL", "MSFT"]
        dates = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"], utc=True)
        fields = [
            "Open",
            "High",
            "Low",
            "Close",
            "Volume",
            "Dividends",
            "Stock Splits",
        ]
        data = pd.DataFrame(
            index=dates,
            columns=pd.MultiIndex.from_product([tickers, fields]),
            dtype=float,
        )
        # AAPL is missing Jan 4; MSFT is missing Jan 2. The download reindexes
        # both to the union and leaves the other symbol's Dividends and Stock
        # Splits at 0.0, so dropna(how="all") keeps those bogus rows.
        valid_dates = {"AAPL": dates[:2], "MSFT": dates[1:]}
        for ticker_index, ticker in enumerate(tickers):
            for row_index, date in enumerate(valid_dates[ticker]):
                base = 100.0 + ticker_index * 10 + row_index
                data.loc[date, (ticker, "Open")] = base
                data.loc[date, (ticker, "High")] = base + 2
                data.loc[date, (ticker, "Low")] = base - 1
                data.loc[date, (ticker, "Close")] = base + 1
                data.loc[date, (ticker, "Volume")] = 1000 + row_index
                data.loc[date, (ticker, "Dividends")] = 0.0
                data.loc[date, (ticker, "Stock Splits")] = 0.0
        for ticker in tickers:
            for date in dates:
                if date not in valid_dates[ticker]:
                    data.loc[date, (ticker, "Dividends")] = 0.0
                    data.loc[date, (ticker, "Stock Splits")] = 0.0

        conn, _ = mock_conn()
        last_date = datetime(2024, 1, 1, tzinfo=UTC)
        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "download", return_value=data),
            patch.object(sync.yf, "Ticker") as ticker,
            patch.object(sync, "execute_values") as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn, tickers, {ticker: last_date for ticker in tickers}
            )

        self.assertEqual(errors, {})
        self.assertEqual(inserted, {"AAPL": 2, "MSFT": 2})
        ticker.assert_not_called()
        statement, rows = execute_values.call_args.args[1:3]
        self.assertIn("ON CONFLICT", statement)
        self.assertEqual(
            sorted((row[0], pd.Timestamp(row[1]).date().isoformat()) for row in rows),
            [
                ("AAPL", "2024-01-02"),
                ("AAPL", "2024-01-03"),
                ("MSFT", "2024-01-03"),
                ("MSFT", "2024-01-04"),
            ],
        )
        for row in rows:
            for price in row[2:6]:
                self.assertTrue(math.isfinite(price))

    def test_all_nan_ticker_inserts_no_rows(self):
        tickers = ["AAPL", "BAD"]
        data = self._download_data(tickers, rows=2)
        for field in ("Open", "High", "Low", "Close", "Volume"):
            data[("BAD", field)] = float("nan")
        data[("BAD", "Dividends")] = 0.0
        data[("BAD", "Stock Splits")] = 0.0

        conn, _ = mock_conn()
        last_date = datetime(2024, 1, 1, tzinfo=UTC)
        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "download", return_value=data),
            patch.object(sync, "execute_values") as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn, tickers, {ticker: last_date for ticker in tickers}
            )

        self.assertEqual(errors, {})
        self.assertEqual(inserted, {"AAPL": 2, "BAD": 0})
        statement, rows = execute_values.call_args.args[1:3]
        self.assertIn("ON CONFLICT", statement)
        self.assertEqual([row[0] for row in rows], ["AAPL", "AAPL"])

    def test_batch_download_uses_ticker_history_auto_adjust_basis(self):
        with patch.object(sync.yf, "download", return_value=pd.DataFrame()) as download:
            sync._download_prices(["AAPL"], start="2024-01-02", end="2024-01-06")

        kwargs = download.call_args.kwargs
        # Ticker.history() defaults to auto_adjust=True; keep the batch path on
        # the same adjusted-price basis so stored prices do not change.
        self.assertIs(kwargs["auto_adjust"], True)
        self.assertIs(kwargs["actions"], True)


class TestSyncFundamentals(unittest.TestCase):
    def test_convert_epoch(self):
        self.assertEqual(
            sync._convert_epoch(1704067200), datetime(2024, 1, 1, tzinfo=UTC)
        )
        for value in (0, -10, "2024-01-01", 1e300):
            with self.subTest(value=value):
                self.assertIsNone(sync._convert_epoch(value))

    def test_successful_refresh_upserts_mapped_fields(self):
        conn, cursor = mock_conn()
        info = {
            "regularMarketPrice": 123.0,
            "shortName": "Apple Inc.",
            "marketCap": 2_000_000_000_000,
            "exDividendDate": 1704067200,
        }
        ticker = MagicMock()
        ticker.info = info
        with (
            patch.object(sync.yf, "Ticker", return_value=ticker),
            patch.object(sync, "datetime", FixedDateTime),
        ):
            self.assertTrue(sync.sync_fundamentals(conn, "AAPL"))

        cursor.execute.assert_called_once()
        values = cursor.execute.call_args.args[1]
        self.assertEqual(values[0], "AAPL")
        self.assertEqual(values[1], FIXED_NOW)
        self.assertIsInstance(values[2], Json)
        self.assertIn("Apple Inc.", values)
        self.assertIn(2_000_000_000_000, values)
        self.assertIn(datetime(2024, 1, 1, tzinfo=UTC), values)
        self.assertEqual(info["_fetched_at"], FIXED_NOW.isoformat())
        conn.commit.assert_called_once()

    def test_missing_market_price_skips_upsert(self):
        conn, cursor = mock_conn()
        ticker = MagicMock()
        ticker.info = {"shortName": "No price"}
        with patch.object(sync.yf, "Ticker", return_value=ticker):
            self.assertFalse(sync.sync_fundamentals(conn, "AAPL"))
        cursor.execute.assert_not_called()
        conn.commit.assert_not_called()

    def test_yfinance_error_is_handled(self):
        conn, cursor = mock_conn()
        with patch.object(sync.yf, "Ticker", side_effect=RuntimeError("offline")):
            self.assertFalse(sync.sync_fundamentals(conn, "AAPL"))
        cursor.execute.assert_not_called()


class TestRecomputeIndicators(unittest.TestCase):
    def test_skips_when_pandas_missing(self):
        conn, _ = mock_conn()
        with (
            patch.object(sync, "HAS_PANDAS", False),
            patch.object(sync, "execute_values") as execute_values,
        ):
            self.assertEqual(sync.recompute_indicators(conn, "AAPL"), 0)
        execute_values.assert_not_called()

    def test_skips_when_price_history_too_short(self):
        conn, _ = mock_conn(fetchall=price_rows(49), fetchone=None)
        with patch.object(sync, "execute_values") as execute_values:
            self.assertEqual(sync.recompute_indicators(conn, "AAPL"), 0)
        execute_values.assert_not_called()

    def test_computes_indicators_and_upserts_rows(self):
        conn, cursor = mock_conn(fetchall=price_rows(60), fetchone=None)
        with (
            patch.object(sync, "execute_values") as execute_values,
            patch.object(sync.sql.Composed, "as_string", return_value="UPSERT SQL"),
        ):
            result = sync.recompute_indicators(conn, "AAPL")

        self.assertEqual(result, 41)
        statement, rows = execute_values.call_args.args[1:3]
        self.assertEqual(statement, "UPSERT SQL")
        self.assertEqual(len(rows), 41)
        self.assertEqual(rows[0][0], "AAPL")
        self.assertEqual(rows[0][1], datetime(2024, 1, 20, tzinfo=UTC))
        self.assertAlmostEqual(rows[0][2], 109.5)
        self.assertIsNone(rows[0][3])
        self.assertAlmostEqual(rows[0][4], 100.0)
        self.assertIsNotNone(rows[-1][3])
        price_query, last_query = cursor.execute.call_args_list
        self.assertIn("price_history", price_query.args[0])
        self.assertEqual(price_query.args[1], ("AAPL",))
        self.assertIn("MAX(date)", last_query.args[0])
        self.assertIn("technical_indicators", last_query.args[0])
        self.assertEqual(last_query.args[1], ("AAPL",))
        conn.commit.assert_called_once()

    def test_upserts_only_dates_after_the_last_stored_indicator(self):
        conn, _cursor = mock_conn(
            fetchall=price_rows(60),
            fetchone={"last_date": datetime(2024, 1, 25, tzinfo=UTC)},
        )
        with (
            patch.object(sync, "execute_values") as execute_values,
            patch.object(sync.sql.Composed, "as_string", return_value="UPSERT SQL"),
        ):
            result = sync.recompute_indicators(conn, "AAPL")

        self.assertEqual(result, 35)
        rows = execute_values.call_args.args[2]
        self.assertEqual(rows[0][1], datetime(2024, 1, 26, tzinfo=UTC))
        self.assertEqual(rows[-1][1], datetime(2024, 2, 29, tzinfo=UTC))
        conn.commit.assert_called_once()

    def test_already_current_indicators_skip_the_upsert(self):
        conn, _cursor = mock_conn(
            fetchall=price_rows(60),
            fetchone={"last_date": datetime(2024, 2, 29, tzinfo=UTC)},
        )
        with patch.object(sync, "execute_values") as execute_values:
            self.assertEqual(sync.recompute_indicators(conn, "AAPL"), 0)
        execute_values.assert_not_called()
        conn.commit.assert_not_called()


class TestMain(unittest.TestCase):
    def setUp(self):
        # Keep the default no ticker case offline and unchanged by preload.
        patcher = patch.dict(os.environ, {"OOBIR_SP500_PRELOAD": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_prices_only_syncs_requested_tickers(self):
        conn = MagicMock()
        with (
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "aapl", "msft", "--prices-only"]),
            patch.object(sync, "sync_prices", return_value=2) as prices,
            patch.object(sync, "sync_prices_batch", side_effect=_run_batch_per_ticker),
            patch.object(sync, "sync_fundamentals") as fundamentals,
            patch.object(sync, "recompute_indicators", return_value=3) as indicators,
        ):
            self.assertEqual(sync.main(), 0)
        self.assertEqual(prices.call_count, 2)
        self.assertEqual(
            [call.args[1] for call in prices.call_args_list], ["AAPL", "MSFT"]
        )
        fundamentals.assert_not_called()
        self.assertEqual(indicators.call_count, 2)
        conn.close.assert_called_once()

    def test_price_phase_prefetches_last_dates_once(self):
        conn = MagicMock()
        last_date = datetime(2024, 1, 3, tzinfo=UTC)
        with (
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "aapl", "msft", "--prices-only"]),
            patch.object(
                sync,
                "get_last_dates",
                return_value={"AAPL": last_date, "MSFT": None},
            ) as get_last_dates,
            patch.object(sync, "sync_prices", return_value=1) as prices,
            patch.object(sync, "sync_prices_batch", side_effect=_run_batch_per_ticker),
            patch.object(sync, "recompute_indicators", return_value=0),
        ):
            self.assertEqual(sync.main(), 0)
        get_last_dates.assert_called_once_with(conn, ["AAPL", "MSFT"])
        self.assertEqual(
            [call.kwargs["last_date"] for call in prices.call_args_list],
            [last_date, None],
        )

    def test_last_date_prefetch_failure_falls_back_per_ticker(self):
        conn = MagicMock()
        with (
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "AAPL", "--prices-only"]),
            patch.object(
                sync, "get_last_dates", side_effect=RuntimeError("database down")
            ),
            patch.object(sync, "sync_prices", return_value=1) as prices,
            patch.object(sync, "recompute_indicators", return_value=0),
        ):
            self.assertEqual(sync.main(), 0)
        prices.assert_called_once_with(conn, "AAPL")

    def test_fundamentals_only_skips_price_and_indicator_phases(self):
        conn = MagicMock()
        with (
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "--fundamentals-only"]),
            patch.object(sync, "get_tracked_tickers", return_value=["AAPL"]),
            patch.object(sync, "sync_prices") as prices,
            patch.object(sync, "sync_fundamentals", return_value=True) as fundamentals,
            patch.object(sync, "recompute_indicators") as indicators,
        ):
            self.assertEqual(sync.main(), 0)
        fundamentals.assert_called_once_with(conn, "AAPL")
        prices.assert_not_called()
        indicators.assert_not_called()
        conn.close.assert_called_once()

    def test_defaults_to_all_tracked_tickers(self):
        conn = MagicMock()
        with (
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py"]),
            patch.object(sync, "get_tracked_tickers", return_value=["AAPL", "MSFT"]),
            patch.object(sync, "sync_prices", return_value=0) as prices,
            patch.object(sync, "sync_prices_batch", side_effect=_run_batch_per_ticker),
            patch.object(sync, "sync_fundamentals", return_value=False) as fundamentals,
            patch.object(sync, "recompute_indicators", return_value=0) as indicators,
        ):
            self.assertEqual(sync.main(), 0)
        self.assertEqual(prices.call_count, 2)
        self.assertEqual(fundamentals.call_count, 2)
        self.assertEqual(indicators.call_count, 2)

    def test_no_tracked_tickers_exits_successfully(self):
        conn = MagicMock()
        with (
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py"]),
            patch.object(sync, "get_tracked_tickers", return_value=[]),
            patch.object(sync, "sync_prices") as prices,
        ):
            self.assertEqual(sync.main(), 0)
        prices.assert_not_called()
        conn.close.assert_called_once()

    def test_phase_errors_are_reported_as_failure(self):
        for failing_phase in (
            "sync_prices",
            "sync_fundamentals",
            "recompute_indicators",
        ):
            with self.subTest(failing_phase=failing_phase):
                conn = MagicMock()
                patches = {
                    "sync_prices": patch.object(sync, "sync_prices", return_value=1),
                    "sync_prices_batch": patch.object(
                        sync, "sync_prices_batch", side_effect=_run_batch_per_ticker
                    ),
                    "sync_fundamentals": patch.object(
                        sync, "sync_fundamentals", return_value=True
                    ),
                    "recompute_indicators": patch.object(
                        sync, "recompute_indicators", return_value=1
                    ),
                }
                patches[failing_phase] = patch.object(
                    sync, failing_phase, side_effect=RuntimeError("boom")
                )
                with ExitStack() as stack:
                    stack.enter_context(
                        patch.object(sync, "get_conn", return_value=conn)
                    )
                    stack.enter_context(patch("sys.argv", ["daily_sync.py", "AAPL"]))
                    for patcher in patches.values():
                        stack.enter_context(patcher)
                    self.assertEqual(sync.main(), 1)
                conn.rollback.assert_called_once()
                conn.close.assert_called_once()


class TestEntrypointWithSQLite(unittest.TestCase):
    """End-to-end entrypoint tests using a temp SQLite substitute for Postgres."""

    def _database(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        path = os.path.join(temp_dir.name, "sync.db")
        _create_sync_schema(path)
        return path

    def test_success_writes_prices_fundamentals_and_indicators(self):
        path = self._database()
        frame = sync_price_frame(60)
        info = {
            "regularMarketPrice": 123.0,
            "shortName": "Apple Inc.",
            "sector": "Technology",
            "marketCap": 999,
            "exDividendDate": 1704067200,
        }

        result = run_sync_entrypoint(
            path,
            ["daily_sync.py", "AAPL"],
            lambda symbol: _StubTicker(symbol, frame, info),
        )

        self.assertEqual(result, 0)
        self.assertEqual(
            sync_table_counts(path),
            {
                "price_history": 60,
                "fundamentals": 1,
                "technical_indicators": 41,
            },
        )
        with closing(sqlite3.connect(path)) as connection:
            first = connection.execute(
                "SELECT ticker, date, close FROM price_history ORDER BY date LIMIT 1"
            ).fetchone()
            last = connection.execute(
                "SELECT ticker, date, close FROM price_history ORDER BY date DESC LIMIT 1"
            ).fetchone()
            fundamental = connection.execute(
                "SELECT ticker, short_name, sector, market_cap FROM fundamentals"
            ).fetchone()
            tickers = connection.execute(
                "SELECT DISTINCT ticker FROM technical_indicators"
            ).fetchall()
        self.assertEqual(first, ("AAPL", "2024-01-01T00:00:00+00:00", 101.0))
        self.assertEqual(last, ("AAPL", "2024-02-29T00:00:00+00:00", 160.0))
        self.assertEqual(fundamental, ("AAPL", "Apple Inc.", "Technology", 999))
        self.assertEqual(tickers, [("AAPL",)])

    def test_batch_inserts_prices_for_many_tickers_in_one_run(self):
        path = self._database()
        frame = sync_price_frame(60)
        info = {"regularMarketPrice": 123.0, "shortName": "Batch Inc."}

        result = run_sync_entrypoint(
            path,
            ["daily_sync.py", "AAPL", "MSFT", "TSLA"],
            lambda symbol: _StubTicker(symbol, frame, info),
        )

        self.assertEqual(result, 0)
        self.assertEqual(
            sync_table_counts(path),
            {
                "price_history": 180,
                "fundamentals": 3,
                "technical_indicators": 123,
            },
        )
        with closing(sqlite3.connect(path)) as connection:
            tickers = {
                row[0]
                for row in connection.execute(
                    "SELECT DISTINCT ticker FROM price_history"
                )
            }
        self.assertEqual(tickers, {"AAPL", "MSFT", "TSLA"})

    def test_partial_failure_keeps_good_ticker_and_returns_failure(self):
        path = self._database()
        frame = sync_price_frame(60)
        info = {"regularMarketPrice": 123.0, "shortName": "Good Inc."}

        def ticker_factory(symbol):
            if symbol == "BAD":
                return _StubTicker(symbol, RuntimeError("yfinance offline"), {})
            return _StubTicker(symbol, frame, info)

        result = run_sync_entrypoint(
            path, ["daily_sync.py", "GOOD", "BAD"], ticker_factory
        )

        self.assertEqual(result, 1)
        self.assertEqual(
            sync_table_counts(path),
            {
                "price_history": 60,
                "fundamentals": 1,
                "technical_indicators": 41,
            },
        )
        with closing(sqlite3.connect(path)) as connection:
            for table in ("price_history", "fundamentals", "technical_indicators"):
                tickers = {
                    row[0]
                    for row in connection.execute(
                        f"SELECT DISTINCT ticker FROM {table}"
                    )
                }
                self.assertEqual(tickers, {"GOOD"})

    def test_empty_database_is_a_successful_noop(self):
        path = self._database()

        def ticker_factory(symbol):
            raise AssertionError(f"unexpected fetch for {symbol}")

        result = run_sync_entrypoint(path, ["daily_sync.py"], ticker_factory)

        self.assertEqual(result, 0)
        self.assertEqual(
            sync_table_counts(path),
            {
                "price_history": 0,
                "fundamentals": 0,
                "technical_indicators": 0,
            },
        )

    def test_empty_yfinance_data_is_a_successful_noop(self):
        path = self._database()
        empty = pd.DataFrame()

        result = run_sync_entrypoint(
            path,
            ["daily_sync.py", "AAPL"],
            lambda symbol: _StubTicker(symbol, empty, {}),
        )

        self.assertEqual(result, 0)
        self.assertEqual(
            sync_table_counts(path),
            {
                "price_history": 0,
                "fundamentals": 0,
                "technical_indicators": 0,
            },
        )


class TestResourceLimits(unittest.TestCase):
    def _env(self, **overrides):
        env = {k: v for k, v in os.environ.items() if not k.startswith("OOBIR_")}
        env["OOBIR_SP500_PRELOAD"] = "0"
        env.update(overrides)
        return patch.dict(os.environ, env, clear=True)

    def test_env_defaults_and_overrides(self):
        with self._env():
            self.assertEqual(sync.sync_batch_size(), 50)
            self.assertEqual(sync.sync_max_tickers(), 0)
            self.assertEqual(sync.sync_batch_pause(), 1.0)

        with self._env(
            OOBIR_SYNC_BATCH_SIZE="3",
            OOBIR_SYNC_MAX_TICKERS="7",
            OOBIR_SYNC_BATCH_PAUSE="0.25",
        ):
            self.assertEqual(sync.sync_batch_size(), 3)
            self.assertEqual(sync.sync_max_tickers(), 7)
            self.assertEqual(sync.sync_batch_pause(), 0.25)

        with self._env(OOBIR_SYNC_BATCH_SIZE="bad", OOBIR_SYNC_MAX_TICKERS="-2"):
            self.assertEqual(sync.sync_batch_size(), 50)
            self.assertEqual(sync.sync_max_tickers(), 0)

    def test_batches_apply_size_and_pause(self):
        with patch.object(sync.time, "sleep") as sleep:
            batches = list(sync._batches(["A", "B", "C", "D", "E"], 2, 0.5))
        self.assertEqual(batches, [["A", "B"], ["C", "D"], ["E"]])
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(0.5)

    def test_max_tickers_caps_run(self):
        conn = MagicMock()
        with (
            tempfile.TemporaryDirectory() as tmp,
            self._env(
                OOBIR_SYNC_MAX_TICKERS="2",
                OOBIR_SYNC_LOCK=os.path.join(tmp, "sync.lock"),
            ),
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "--prices-only"]),
            patch.object(sync, "get_tracked_tickers", return_value=["A", "B", "C"]),
            patch.object(sync, "sync_prices", return_value=0) as prices,
            patch.object(sync, "sync_prices_batch", side_effect=_run_batch_per_ticker),
            patch.object(sync, "recompute_indicators", return_value=0),
        ):
            self.assertEqual(sync.main(), 0)
        self.assertEqual([call.args[1] for call in prices.call_args_list], ["A", "B"])

    def test_lock_prevents_second_sync(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            self._env(OOBIR_SYNC_LOCK=os.path.join(tmp, "sync.lock")),
            sync.job_lock.file_lock(os.path.join(tmp, "sync.lock")),
            patch.object(sync, "get_conn") as get_conn,
            patch.object(sync, "sync_prices") as prices,
            patch("sys.argv", ["daily_sync.py", "AAPL"]),
        ):
            self.assertNotEqual(sync.main(), 0)
        get_conn.assert_not_called()
        prices.assert_not_called()

    def test_heavy_lock_prevents_sync(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            self._env(
                OOBIR_SYNC_LOCK=os.path.join(tmp, "sync.lock"),
                OOBIR_HEAVY_JOB_LOCK=os.path.join(tmp, "heavy.lock"),
            ),
            sync.job_lock.file_lock(os.path.join(tmp, "heavy.lock")),
            patch.object(sync, "get_conn") as get_conn,
            patch.object(sync, "sync_prices") as prices,
            patch("sys.argv", ["daily_sync.py", "AAPL"]),
        ):
            self.assertNotEqual(sync.main(), 0)
        get_conn.assert_not_called()
        prices.assert_not_called()

    def test_sync_lock_released_on_success(self):
        conn = MagicMock()
        with (
            tempfile.TemporaryDirectory() as tmp,
            self._env(OOBIR_SYNC_LOCK=os.path.join(tmp, "sync.lock")),
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "--prices-only"]),
            patch.object(sync, "get_tracked_tickers", return_value=["AAPL"]),
            patch.object(sync, "sync_prices", return_value=0),
            patch.object(sync, "sync_prices_batch", side_effect=_run_batch_per_ticker),
            patch.object(sync, "recompute_indicators", return_value=0),
        ):
            self.assertEqual(sync.main(), 0)
        with sync.job_lock.file_lock(os.path.join(tmp, "sync.lock")):
            pass

    def test_sync_lock_released_on_failure(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            self._env(OOBIR_SYNC_LOCK=os.path.join(tmp, "sync.lock")),
            patch.object(sync, "get_conn", side_effect=RuntimeError("db down")),
            patch("sys.argv", ["daily_sync.py", "AAPL"]),
            self.assertRaises(RuntimeError),
        ):
            sync.main()
        with sync.job_lock.file_lock(os.path.join(tmp, "sync.lock")):
            pass


class TestSp500Preload(unittest.TestCase):
    """Offline coverage of the S&P 500 preload in the daily sync."""

    def _env(self, **overrides):
        env = {k: v for k, v in os.environ.items() if not k.startswith("OOBIR_")}
        env.update(overrides)
        return patch.dict(os.environ, env, clear=True)

    def run_with_preload(self, argv, tracked, members, source="wikipedia", **env):
        """Run main with mocked constituents and return mocks plus output."""
        conn = MagicMock()
        with tempfile.TemporaryDirectory() as tmp:
            environment = dict(env)
            environment.setdefault("OOBIR_SYNC_LOCK", os.path.join(tmp, "sync.lock"))
            environment.setdefault("OOBIR_SYNC_BATCH_PAUSE", "0")
            with (
                self._env(**environment),
                patch.object(sync, "get_conn", return_value=conn),
                patch("sys.argv", argv),
                patch.object(sync, "get_tracked_tickers", return_value=tracked),
                patch.object(
                    sync.sp500_universe,
                    "get_sp500_tickers",
                    return_value=(members, source),
                ) as fetch,
                patch.object(sync, "sync_prices", return_value=0) as prices,
                patch.object(
                    sync, "sync_prices_batch", side_effect=_run_batch_per_ticker
                ),
                patch.object(sync, "sync_fundamentals", return_value=False),
                patch.object(sync, "recompute_indicators", return_value=0),
                redirect_stdout(io.StringIO()) as output,
            ):
                result = sync.main()
        return result, prices, fetch, output.getvalue()

    def test_enabled_and_period_settings(self):
        with self._env():
            self.assertTrue(sync.sp500_preload_enabled())
            self.assertEqual(sync.sp500_preload_max_new(), 50)
            self.assertEqual(sync.sp500_preload_period(), "1y")
        with self._env(
            OOBIR_SP500_PRELOAD="off",
            OOBIR_SP500_PRELOAD_MAX_NEW="3",
            OOBIR_SP500_PRELOAD_PERIOD="6mo",
        ):
            self.assertFalse(sync.sp500_preload_enabled())
            self.assertEqual(sync.sp500_preload_max_new(), 3)
            self.assertEqual(sync.sp500_preload_period(), "6mo")
        with self._env(OOBIR_SP500_PRELOAD_MAX_NEW="bad"):
            self.assertEqual(sync.sp500_preload_max_new(), 50)

    def test_candidates_are_missing_members_up_to_cap(self):
        members = [f"T{i:03d}" for i in range(60)]
        with (
            self._env(OOBIR_SP500_PRELOAD_MAX_NEW="3"),
            patch.object(
                sync.sp500_universe,
                "get_sp500_tickers",
                return_value=(members, "wikipedia"),
            ),
        ):
            result = sync.sp500_preload_candidates(["T000", "T001"])
        self.assertEqual(result["source"], "wikipedia")
        self.assertEqual(result["already_stored"], 2)
        self.assertEqual(len(result["missing"]), 58)
        self.assertEqual(result["selected"], ["T002", "T003", "T004"])

        with (
            self._env(OOBIR_SP500_PRELOAD_MAX_NEW="0"),
            patch.object(
                sync.sp500_universe,
                "get_sp500_tickers",
                return_value=(members, "fallback"),
            ),
        ):
            result = sync.sp500_preload_candidates([])
        self.assertEqual(result["selected"], [])

    def test_new_members_use_short_period_and_existing_tickers_do_not(self):
        members = ["AAPL", "BBB", "CCC", "AAA"]
        result, prices, fetch, output = self.run_with_preload(
            ["daily_sync.py"],
            ["AAPL"],
            members,
            OOBIR_SP500_PRELOAD_MAX_NEW="2",
        )
        self.assertEqual(result, 0)
        fetch.assert_called_once_with()
        self.assertEqual(
            [call.args[1] for call in prices.call_args_list], ["AAPL", "AAA", "BBB"]
        )
        self.assertNotIn("initial_period", prices.call_args_list[0].kwargs)
        self.assertEqual(
            [call.kwargs["initial_period"] for call in prices.call_args_list[1:]],
            ["1y", "1y"],
        )
        self.assertIn("source=wikipedia", output)
        self.assertIn("members=4", output)
        self.assertIn("already stored=1", output)
        self.assertIn("added this run=2", output)
        self.assertIn("still pending=1", output)

    def test_period_can_be_overridden(self):
        _result, prices, _fetch, _output = self.run_with_preload(
            ["daily_sync.py"],
            [],
            ["AAA"],
            OOBIR_SP500_PRELOAD_PERIOD="6mo",
        )
        self.assertEqual(prices.call_args_list[0].kwargs["initial_period"], "6mo")

    def test_explicit_tickers_are_unchanged(self):
        result, prices, fetch, _output = self.run_with_preload(
            ["daily_sync.py", "aapl", "msft"],
            ["AAPL"],
            ["AAA", "BBB"],
        )
        self.assertEqual(result, 0)
        fetch.assert_not_called()
        self.assertEqual(
            [call.args[1] for call in prices.call_args_list], ["AAPL", "MSFT"]
        )
        self.assertTrue(
            all("initial_period" not in c.kwargs for c in prices.call_args_list)
        )

    def test_off_switch_by_environment(self):
        result, prices, fetch, _output = self.run_with_preload(
            ["daily_sync.py"],
            ["AAPL"],
            ["AAA"],
            OOBIR_SP500_PRELOAD="0",
        )
        self.assertEqual(result, 0)
        fetch.assert_not_called()
        self.assertEqual([call.args[1] for call in prices.call_args_list], ["AAPL"])

    def test_off_switch_by_flag(self):
        result, prices, fetch, _output = self.run_with_preload(
            ["daily_sync.py", "--no-sp500-preload"],
            ["AAPL"],
            ["AAA"],
        )
        self.assertEqual(result, 0)
        fetch.assert_not_called()
        self.assertEqual([call.args[1] for call in prices.call_args_list], ["AAPL"])

    def test_max_tickers_keeps_tracked_tickers_first(self):
        result, prices, _fetch, output = self.run_with_preload(
            ["daily_sync.py"],
            ["AAPL"],
            ["AAPL", "AAA", "BBB"],
            OOBIR_SYNC_MAX_TICKERS="1",
        )
        self.assertEqual(result, 0)
        self.assertEqual([call.args[1] for call in prices.call_args_list], ["AAPL"])
        self.assertIn("left no room", output)
        self.assertIn("added this run=0", output)
        self.assertIn("still pending=2", output)

        _result, prices, _fetch, output = self.run_with_preload(
            ["daily_sync.py"],
            ["AAPL"],
            ["AAPL", "AAA", "BBB"],
            OOBIR_SYNC_MAX_TICKERS="2",
        )
        self.assertEqual(
            [call.args[1] for call in prices.call_args_list], ["AAPL", "AAA"]
        )
        self.assertEqual(prices.call_args_list[1].kwargs["initial_period"], "1y")
        self.assertIn("excluded 1 of 2", output)


class TestDailySyncCoverageGaps(unittest.TestCase):
    """Focused coverage for conversion, fallback, and batching branches."""

    def test_finite_float_rejects_invalid_and_non_finite_values(self):
        cases = [
            (None, None),
            ("not-a-number", None),
            (float("nan"), None),
            (float("inf"), None),
            (float("-inf"), None),
            (3, 3.0),
            ("2.5", 2.5),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(sync._finite_float(value), expected)

    def test_insert_price_rows_with_no_rows_skips_database(self):
        conn = MagicMock()
        self.assertEqual(sync._insert_price_rows(conn, []), 0)
        conn.cursor.assert_not_called()
        conn.commit.assert_not_called()

    def test_downloaded_frame_handles_missing_and_ungrouped_frames(self):
        single = price_history(1)
        grouped = pd.concat({"AAPL": single, "MSFT": price_history(1)}, axis=1)

        for data in (None, pd.DataFrame()):
            with self.subTest(data=data):
                self.assertIsNone(sync._downloaded_frame(data, "AAPL"))

        # A frame without grouped columns is returned unchanged.
        self.assertIs(sync._downloaded_frame(single, "AAPL"), single)
        pd.testing.assert_frame_equal(sync._downloaded_frame(grouped, "AAPL"), single)
        # A symbol absent from a grouped download yields no frame.
        self.assertIsNone(sync._downloaded_frame(grouped, "TSLA"))

    def test_batch_insert_falls_back_and_records_failed_ticker(self):
        tickers = ["AAPL", "MSFT"]
        data = pd.concat({ticker: price_history(1) for ticker in tickers}, axis=1)
        last_date = datetime(2024, 1, 3, tzinfo=UTC)
        conn, _ = mock_conn()

        with (
            patch.object(sync, "datetime", FixedDateTime),
            patch.object(sync.yf, "download", return_value=data),
            patch.object(
                sync,
                "execute_values",
                side_effect=[
                    RuntimeError("batch insert failed"),
                    None,
                    RuntimeError("MSFT insert failed"),
                ],
            ) as execute_values,
        ):
            inserted, errors = sync.sync_prices_batch(
                conn, tickers, {ticker: last_date for ticker in tickers}
            )

        self.assertEqual(inserted, {"AAPL": 1, "MSFT": 0})
        self.assertEqual(errors, {"MSFT": "MSFT insert failed"})
        self.assertEqual(execute_values.call_count, 3)
        self.assertEqual(conn.commit.call_count, 1)
        self.assertEqual(conn.rollback.call_count, 2)

    def test_main_reports_batch_failure_and_rolls_back(self):
        conn = MagicMock()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {
                    "OOBIR_SYNC_LOCK": os.path.join(tmp, "sync.lock"),
                    "OOBIR_SYNC_BATCH_PAUSE": "0",
                    "OOBIR_SP500_PRELOAD": "0",
                },
                clear=False,
            ),
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "AAPL", "MSFT", "--prices-only"]),
            patch.object(
                sync,
                "get_last_dates",
                return_value={"AAPL": None, "MSFT": None},
            ),
            patch.object(
                sync,
                "sync_prices_batch",
                side_effect=RuntimeError("batch down"),
            ),
            patch.object(sync, "recompute_indicators", return_value=0),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(sync.main(), 1)

        self.assertIn("Price batch ERROR", output.getvalue())
        conn.rollback.assert_called_once()

    def test_main_batches_preloaded_tickers_and_counts_per_ticker_errors(self):
        conn = MagicMock()
        preload = {
            "source": "file",
            "members": ["AAPL", "NEW"],
            "already_stored": 1,
            "missing": ["NEW"],
            "selected": ["NEW"],
        }

        def fake_sync(_conn, ticker, **kwargs):
            if ticker == "AAPL":
                raise RuntimeError("AAPL failed")
            self.assertEqual(kwargs, {"initial_period": "1y"})
            return 2

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {
                    "OOBIR_SYNC_LOCK": os.path.join(tmp, "sync.lock"),
                    "OOBIR_SYNC_BATCH_SIZE": "1",
                    "OOBIR_SYNC_BATCH_PAUSE": "0",
                    "OOBIR_SP500_PRELOAD": "1",
                },
                clear=False,
            ),
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "--prices-only"]),
            patch.object(sync, "get_tracked_tickers", return_value=["AAPL"]),
            patch.object(sync, "sp500_preload_candidates", return_value=preload),
            patch.object(
                sync,
                "get_last_dates",
                side_effect=RuntimeError("no bulk lookup"),
            ),
            patch.object(sync, "sync_prices", side_effect=fake_sync) as prices,
            patch.object(sync, "recompute_indicators", return_value=0),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(sync.main(), 1)

        text = output.getvalue()
        self.assertIn("Processing 2 tickers in batches of 1", text)
        self.assertIn("Last-date prefetch failed", text)
        self.assertIn("AAPL: ERROR", text)
        self.assertEqual(
            [call.args[1] for call in prices.call_args_list], ["AAPL", "NEW"]
        )
        conn.rollback.assert_called_once()

    def test_missing_pandas_disables_indicator_recomputation(self):
        import importlib

        original = sys.modules.get("pandas")
        try:
            sys.modules["pandas"] = None
            reloaded = importlib.reload(sync)
            self.assertFalse(reloaded.HAS_PANDAS)
            self.assertEqual(reloaded.recompute_indicators(MagicMock(), "AAPL"), 0)
        finally:
            if original is None:
                sys.modules.pop("pandas", None)
            else:
                sys.modules["pandas"] = original
            importlib.reload(sync)

        self.assertTrue(sync.HAS_PANDAS)


class TestUncoveredSyncBranches(unittest.TestCase):
    """Cover provider and lock branches that the happy path does not hit."""

    def test_history_that_yields_no_rows_inserts_nothing(self):
        conn, cursor = mock_conn(fetchone=None)
        history = MagicMock()
        history.empty = False
        history.iterrows.return_value = iter(())
        ticker = MagicMock()
        ticker.history.return_value = history
        with patch.object(sync.yf, "Ticker", return_value=ticker):
            self.assertEqual(sync.sync_prices(conn, "AAPL"), 0)
        conn.commit.assert_not_called()
        cursor.executemany = None

    def test_all_null_closes_produce_no_indicator_rows(self):
        rows = price_rows(50)
        for row in rows:
            row["close"] = None
        conn, _cursor = mock_conn(fetchall=rows, fetchone=None)
        with patch.object(sync, "execute_values") as execute_values:
            self.assertEqual(sync.recompute_indicators(conn, "AAPL"), 0)
        execute_values.assert_not_called()

    def test_free_heavy_lock_still_runs_the_sync(self):
        conn = MagicMock()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {
                    "OOBIR_SYNC_LOCK": os.path.join(tmp, "sync.lock"),
                    "OOBIR_HEAVY_JOB_LOCK": os.path.join(tmp, "heavy.lock"),
                },
                clear=False,
            ),
            patch.object(sync, "get_conn", return_value=conn),
            patch("sys.argv", ["daily_sync.py", "AAPL", "--prices-only"]),
            patch.object(sync, "sync_prices", return_value=1) as prices,
            patch.object(sync, "sync_prices_batch", side_effect=_run_batch_per_ticker),
            patch.object(sync, "recompute_indicators", return_value=0),
        ):
            self.assertEqual(sync.main(), 0)
        prices.assert_called_once()

    def test_script_adds_repo_root_when_launched_outside_checkout(self):
        import runpy

        script = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "scripts",
            "daily_sync.py",
        )
        repo_root = os.path.dirname(os.path.dirname(script))
        search_path = [entry for entry in sys.path if entry != repo_root]

        with patch.object(sys, "path", search_path):
            runpy.run_path(script, run_name="daily_sync_path_probe")
            self.assertEqual(sys.path[0], repo_root)

    def test_script_entrypoint_exits_with_main_status(self):
        import runpy

        conn = MagicMock()
        cursor = MagicMock()
        cursor.fetchone.return_value = None
        cursor.fetchall.return_value = []
        conn.cursor.return_value.__enter__.return_value = cursor
        conn.cursor.return_value.__exit__.return_value = False
        script = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "scripts",
            "daily_sync.py",
        )
        old_main = sys.modules.get("__main__")
        try:
            with (
                tempfile.TemporaryDirectory() as tmp,
                patch.dict(
                    os.environ,
                    {"OOBIR_SYNC_LOCK": os.path.join(tmp, "sync.lock")},
                    clear=False,
                ),
                patch("sys.argv", ["daily_sync.py", "AAPL", "--prices-only"]),
                patch("psycopg2.connect", return_value=conn),
                patch("yfinance.Ticker") as ticker,
                patch("yfinance.download", return_value=pd.DataFrame()),
                self.assertRaises(SystemExit) as ctx,
            ):
                ticker.return_value.history.return_value = pd.DataFrame()
                runpy.run_path(script, run_name="__main__")
        finally:
            if old_main is not None:
                sys.modules["__main__"] = old_main
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
