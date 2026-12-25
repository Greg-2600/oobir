"""Offline unit tests for scripts/compute_technical_indicators.py.

The indicator math uses in-memory pandas frames; database calls are stubbed
with MagicMock cursors. No live database, network, or browser is involved.
"""

import os
import runpy
import sys
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import compute_technical_indicators as indicators


def fake_conn():
    """Return a mocked connection whose context manager yields itself."""
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = False
    cursor = MagicMock()
    conn.cursor.return_value.__enter__ = MagicMock(return_value=cursor)
    conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
    return conn, cursor


def price_frame(n=60):
    """Build a deterministic, strictly rising OHLCV-shaped price frame."""
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"),
            "close": [100.0 + i for i in range(n)],
            "volume": [1000.0 + i for i in range(n)],
        }
    )


class TestGetConn(unittest.TestCase):
    def test_environment_overrides(self):
        env = {
            "PGHOST": "db",
            "PGPORT": "6543",
            "PGDATABASE": "indicators",
            "PGUSER": "reader",
            "PGPASSWORD": "fake-password",
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(indicators.psycopg2, "connect") as connect,
        ):
            indicators.get_conn()

        connect.assert_called_once_with(
            host="db",
            port=6543,
            dbname="indicators",
            user="reader",
            password="fake-password",
        )

    def test_defaults_when_environment_is_empty(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(indicators.psycopg2, "connect") as connect,
        ):
            indicators.get_conn()

        connect.assert_called_once_with(
            host="localhost",
            port=5432,
            dbname="oobir",
            user="oobir",
            password="oobir",
        )


class TestGetTickers(unittest.TestCase):
    def test_returns_distinct_tickers_in_query_order(self):
        conn, cursor = fake_conn()
        cursor.fetchall.return_value = [("AAPL",), ("MSFT",)]

        self.assertEqual(indicators.get_tickers(conn), ["AAPL", "MSFT"])
        cursor.execute.assert_called_once_with(
            "SELECT DISTINCT ticker FROM price_history ORDER BY ticker"
        )

    def test_no_rows_returns_empty_list(self):
        conn, cursor = fake_conn()
        cursor.fetchall.return_value = []

        self.assertEqual(indicators.get_tickers(conn), [])


class TestFetchPrices(unittest.TestCase):
    def test_no_rows_returns_empty_frame(self):
        conn, cursor = fake_conn()
        cursor.fetchall.return_value = []

        frame = indicators.fetch_prices(conn, "AAPL")

        self.assertTrue(frame.empty)
        cursor.execute.assert_called_once_with(
            "SELECT date, close, volume FROM price_history WHERE ticker = %s ORDER BY date",
            ("AAPL",),
        )

    def test_parses_utc_dates_and_sorts_by_date(self):
        conn, cursor = fake_conn()
        cursor.fetchall.return_value = [
            {"date": "2024-01-03", "close": 3.0, "volume": 30},
            {"date": "2024-01-01", "close": 1.0, "volume": 10},
            {"date": "2024-01-02", "close": 2.0, "volume": 20},
        ]

        frame = indicators.fetch_prices(conn, "aapl")

        expected_dates = pd.to_datetime(
            ["2024-01-01", "2024-01-02", "2024-01-03"], utc=True
        )
        self.assertEqual(list(frame["date"]), list(expected_dates))
        self.assertEqual(list(frame["close"]), [1.0, 2.0, 3.0])
        self.assertEqual(list(frame["volume"]), [10, 20, 30])
        self.assertEqual(list(frame.index), [0, 1, 2])
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(frame["date"]))
        self.assertEqual(str(frame["date"].dt.tz), "UTC")


class TestCompute(unittest.TestCase):
    def test_adds_every_expected_column_in_place(self):
        frame = price_frame()
        expected = {
            "sma_20",
            "sma_50",
            "rsi_14",
            "macd",
            "macd_signal",
            "macd_histogram",
            "bb_upper",
            "bb_middle",
            "bb_lower",
            "volume_avg_20",
            "volume_ratio",
        }

        result = indicators.compute(frame)

        self.assertIs(result, frame)
        self.assertTrue(expected.issubset(result.columns))

    def test_sma_matches_rolling_mean(self):
        frame = price_frame()
        result = indicators.compute(frame)

        pd.testing.assert_series_equal(
            result["sma_20"],
            frame["close"].rolling(window=20).mean(),
            check_names=False,
        )
        pd.testing.assert_series_equal(
            result["sma_50"],
            frame["close"].rolling(window=50).mean(),
            check_names=False,
        )
        self.assertTrue(result["sma_20"].iloc[:19].isna().all())
        self.assertAlmostEqual(result["sma_20"].iloc[19], sum(range(100, 120)) / 20)

    def test_rsi_is_100_for_monotonic_gains(self):
        result = indicators.compute(price_frame())

        self.assertTrue((result["rsi_14"].iloc[14:] == 100).all())

    def test_rsi_is_nan_for_flat_prices(self):
        frame = price_frame(30)
        frame["close"] = 100.0

        result = indicators.compute(frame)

        self.assertTrue(result["rsi_14"].isna().all())

    def test_macd_bollinger_and_volume_relationships(self):
        frame = price_frame()
        result = indicators.compute(frame)

        ema_12 = frame["close"].ewm(span=12).mean()
        ema_26 = frame["close"].ewm(span=26).mean()
        pd.testing.assert_series_equal(
            result["macd"], ema_12 - ema_26, check_names=False
        )
        pd.testing.assert_series_equal(
            result["macd_signal"],
            result["macd"].ewm(span=9).mean(),
            check_names=False,
        )
        pd.testing.assert_series_equal(
            result["macd_histogram"],
            result["macd"] - result["macd_signal"],
            check_names=False,
        )

        bb_std = frame["close"].rolling(window=20).std()
        pd.testing.assert_series_equal(
            result["bb_middle"], result["sma_20"], check_names=False
        )
        pd.testing.assert_series_equal(
            result["bb_upper"], result["bb_middle"] + (bb_std * 2), check_names=False
        )
        pd.testing.assert_series_equal(
            result["bb_lower"], result["bb_middle"] - (bb_std * 2), check_names=False
        )

        pd.testing.assert_series_equal(
            result["volume_avg_20"],
            frame["volume"].rolling(window=20).mean(),
            check_names=False,
        )
        pd.testing.assert_series_equal(
            result["volume_ratio"],
            frame["volume"] / result["volume_avg_20"],
            check_names=False,
        )


class TestStoreIndicators(unittest.TestCase):
    def test_empty_frame_stores_nothing(self):
        conn, _ = fake_conn()

        with patch.object(indicators, "execute_values") as execute:
            count = indicators.store_indicators(conn, "AAPL", pd.DataFrame())

        self.assertEqual(count, 0)
        execute.assert_not_called()

    def test_rows_with_nan_sma_are_skipped(self):
        conn, _ = fake_conn()
        frame = indicators.compute(price_frame(10))

        with patch.object(indicators, "execute_values") as execute:
            count = indicators.store_indicators(conn, "AAPL", frame)

        self.assertEqual(count, 0)
        execute.assert_not_called()

    def test_stores_ready_rows_and_converts_nan_to_none(self):
        conn, cursor = fake_conn()
        frame = indicators.compute(price_frame(25))

        with patch.object(indicators, "execute_values") as execute:
            count = indicators.store_indicators(conn, "AAPL", frame)

        self.assertEqual(count, 6)
        execute.assert_called_once()
        args, kwargs = execute.call_args
        self.assertIs(args[0], cursor)
        self.assertIn("INSERT INTO technical_indicators", args[1])
        self.assertIn("ON CONFLICT (ticker, date) DO UPDATE", args[1])
        self.assertEqual(kwargs, {"page_size": 1000})

        rows = args[2]
        self.assertEqual(len(rows), 6)
        first = rows[0]
        self.assertEqual(len(first), 13)
        self.assertEqual(first[0], "AAPL")
        self.assertEqual(first[1], frame["date"].iloc[19])
        self.assertAlmostEqual(first[2], frame["sma_20"].iloc[19])
        self.assertIsNone(first[3])
        for value in first[4:]:
            self.assertTrue(value is None or isinstance(value, float))


class TestMain(unittest.TestCase):
    def run_main(self, argv):
        with patch.object(sys, "argv", argv), patch("builtins.print") as output:
            result = indicators.main()
        return result, [call.args[0] for call in output.call_args_list]

    def test_no_tickers_returns_zero(self):
        conn, _ = fake_conn()
        with (
            patch.object(indicators, "get_conn", return_value=conn),
            patch.object(indicators, "get_tickers", return_value=[]) as get_tickers,
        ):
            result, printed = self.run_main(["prog"])

        self.assertEqual(result, 0)
        get_tickers.assert_called_once_with(conn)
        self.assertEqual(printed, ["No tickers found in price_history."])
        conn.commit.assert_not_called()

    def test_explicit_tickers_uppercased_and_empty_data_skipped(self):
        conn, _ = fake_conn()
        frame = price_frame(25)
        with (
            patch.object(indicators, "get_conn", return_value=conn),
            patch.object(indicators, "get_tickers") as get_tickers,
            patch.object(
                indicators, "fetch_prices", side_effect=[frame, pd.DataFrame()]
            ) as fetch,
            patch.object(indicators, "store_indicators", return_value=6) as store,
        ):
            result, printed = self.run_main(["prog", "aapl", "msft"])

        self.assertEqual(result, 0)
        get_tickers.assert_not_called()
        self.assertEqual(
            [call.args for call in fetch.call_args_list],
            [(conn, "AAPL"), (conn, "MSFT")],
        )
        store.assert_called_once()
        self.assertIs(store.call_args.args[0], conn)
        self.assertEqual(store.call_args.args[1], "AAPL")
        self.assertIs(store.call_args.args[2], frame)
        self.assertEqual(
            printed,
            [
                "AAPL: 6 indicator rows",
                "Skip MSFT: no price data",
                "Done. Stored 6 total indicator rows.",
            ],
        )
        conn.commit.assert_called_once_with()

    def test_discovers_tickers_when_none_given(self):
        conn, _ = fake_conn()
        with (
            patch.object(indicators, "get_conn", return_value=conn),
            patch.object(
                indicators, "get_tickers", return_value=["goog"]
            ) as get_tickers,
            patch.object(indicators, "fetch_prices", return_value=price_frame(25)),
            patch.object(indicators, "store_indicators", return_value=2),
        ):
            result, printed = self.run_main(["prog"])

        self.assertEqual(result, 0)
        get_tickers.assert_called_once_with(conn)
        self.assertEqual(printed[-1], "Done. Stored 2 total indicator rows.")
        conn.commit.assert_called_once_with()

    def test_script_entrypoint_exits_zero(self):
        conn, cursor = fake_conn()
        cursor.fetchall.return_value = []
        with (
            patch.object(sys, "argv", ["prog"]),
            patch.object(indicators.psycopg2, "connect", return_value=conn),
            patch("builtins.print") as output,
            patch.dict(sys.modules),
            self.assertRaises(SystemExit) as raised,
        ):
            sys.modules.pop("scripts.compute_technical_indicators", None)
            runpy.run_module(
                "scripts.compute_technical_indicators", run_name="__main__"
            )

        self.assertEqual(raised.exception.code, 0)
        output.assert_called_once_with("No tickers found in price_history.")


class TestComputeEdgeCases(unittest.TestCase):
    """Edge-case inputs: empty, sub-window, constant, and missing values."""

    def test_empty_frame_with_columns_stays_empty(self):
        frame = pd.DataFrame(
            {
                "date": pd.Series([], dtype="datetime64[ns, UTC]"),
                "close": pd.Series([], dtype=float),
                "volume": pd.Series([], dtype=float),
            }
        )

        result = indicators.compute(frame)

        self.assertTrue(result.empty)
        for column in (
            "sma_20",
            "sma_50",
            "rsi_14",
            "macd",
            "macd_signal",
            "macd_histogram",
            "bb_upper",
            "bb_middle",
            "bb_lower",
            "volume_avg_20",
            "volume_ratio",
        ):
            with self.subTest(column=column):
                self.assertIn(column, result.columns)

    def test_single_row_frame_defines_only_macd(self):
        result = indicators.compute(price_frame(1))

        for column in (
            "sma_20",
            "sma_50",
            "rsi_14",
            "bb_upper",
            "bb_middle",
            "bb_lower",
            "volume_avg_20",
            "volume_ratio",
        ):
            with self.subTest(column=column):
                self.assertTrue(result[column].isna().all())
        # ewm needs no minimum history, so one row still yields a flat MACD.
        self.assertEqual(result["macd"].iloc[0], 0.0)
        self.assertEqual(result["macd_signal"].iloc[0], 0.0)
        self.assertEqual(result["macd_histogram"].iloc[0], 0.0)

    def test_frame_shorter_than_rolling_windows_is_all_nan(self):
        result = indicators.compute(price_frame(10))

        for column in (
            "sma_20",
            "sma_50",
            "rsi_14",
            "bb_upper",
            "bb_middle",
            "bb_lower",
            "volume_avg_20",
            "volume_ratio",
        ):
            with self.subTest(column=column):
                self.assertTrue(result[column].isna().all())
        self.assertTrue(result["macd"].notna().all())
        self.assertTrue(result["macd_signal"].notna().all())
        self.assertTrue(result["macd_histogram"].notna().all())
        # A rising series puts the fast EMA above the slow one after row one.
        self.assertEqual(result["macd"].iloc[0], 0.0)
        self.assertTrue((result["macd"].iloc[1:] > 0).all())

    def test_exact_twenty_rows_warm_up_boundary(self):
        result = indicators.compute(price_frame(20))

        # sma_20 fills in only on the final row; sma_50 never fills in.
        self.assertTrue(result["sma_20"].iloc[:19].isna().all())
        self.assertAlmostEqual(result["sma_20"].iloc[19], sum(range(100, 120)) / 20)
        self.assertTrue(result["sma_50"].isna().all())
        # RSI needs 14 deltas, so it starts at row 14 (index 13).
        self.assertTrue(result["rsi_14"].iloc[:13].isna().all())
        self.assertTrue((result["rsi_14"].iloc[13:] == 100).all())

    def test_constant_prices_collapse_bands_and_zero_macd(self):
        frame = price_frame(30)
        frame["close"] = 100.0
        frame["volume"] = 500.0

        result = indicators.compute(frame)

        # Zero variance collapses the Bollinger bands onto the middle band.
        for column in ("bb_upper", "bb_middle", "bb_lower"):
            with self.subTest(column=column):
                defined = result[column].dropna()
                self.assertFalse(defined.empty)
                self.assertTrue((defined == 100.0).all())
        # Moving averages of a constant series stay constant.
        self.assertAlmostEqual(result["sma_20"].iloc[19], 100.0)
        self.assertTrue((result["sma_50"].dropna() == 100.0).all())
        # Equal EMAs make the MACD line, signal, and histogram zero.
        for column in ("macd", "macd_signal", "macd_histogram"):
            with self.subTest(column=column):
                self.assertTrue((result[column] == 0).all())
        # Equal gain/loss averages leave RSI undefined (0 / 0).
        self.assertTrue(result["rsi_14"].isna().all())
        # Constant volume gives a ratio of exactly 1 once the window fills.
        self.assertTrue((result["volume_ratio"].iloc[19:] == 1.0).all())

    def test_missing_close_values_propagate_through_windows(self):
        frame = price_frame(40)
        frame.loc[25, "close"] = float("nan")

        result = indicators.compute(frame)

        # Warm-up NaNs, then valid SMA until the gap poisons every window.
        self.assertTrue(result["sma_20"].iloc[:19].isna().all())
        self.assertTrue(result["sma_20"].iloc[19:25].notna().all())
        self.assertTrue(result["sma_20"].iloc[25:].isna().all())
        self.assertTrue(result["bb_upper"].iloc[25:].isna().all())
        self.assertTrue(result["bb_lower"].iloc[25:].isna().all())
        # ewm skips missing values, so MACD survives the gap.
        self.assertTrue(result["macd"].notna().all())
        self.assertTrue(result["macd_histogram"].notna().all())
        # A missing delta is treated as no change, keeping RSI defined.
        self.assertTrue(result["rsi_14"].iloc[:13].isna().all())
        self.assertTrue(result["rsi_14"].iloc[13:].notna().all())
        # Volume data is untouched by a missing close.
        self.assertTrue(result["volume_avg_20"].iloc[19:].notna().all())
        self.assertTrue(result["volume_ratio"].iloc[19:].notna().all())

    def test_all_zero_volume_yields_zero_average_and_undefined_ratio(self):
        frame = price_frame(30)
        frame["volume"] = 0.0

        result = indicators.compute(frame)

        # A zero-volume window averages to exactly 0 once it fills in.
        self.assertTrue(result["volume_avg_20"].iloc[:19].isna().all())
        self.assertTrue((result["volume_avg_20"].iloc[19:] == 0.0).all())
        # 0 / 0 leaves the ratio undefined for every row.
        self.assertTrue(result["volume_ratio"].isna().all())
        # Price indicators do not depend on volume.
        self.assertTrue(result["sma_20"].iloc[19:].notna().all())
        self.assertTrue((result["rsi_14"].iloc[14:] == 100).all())
        self.assertTrue(result["macd"].notna().all())

    def test_single_zero_volume_row_zeroes_only_its_own_ratio(self):
        frame = price_frame(30)
        frame.loc[22, "volume"] = 0.0

        result = indicators.compute(frame)

        # The zero row itself reports a ratio of 0 against a positive average.
        self.assertEqual(result["volume_ratio"].iloc[22], 0.0)
        # Neighboring rows stay defined; the average dips but never hits 0.
        self.assertTrue(result["volume_ratio"].iloc[19:22].notna().all())
        self.assertTrue(result["volume_ratio"].iloc[23:].notna().all())
        self.assertTrue((result["volume_avg_20"].dropna() > 0).all())

    def test_compute_requires_close_and_volume_columns(self):
        frame = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC"),
            }
        )

        with self.assertRaises(KeyError):
            indicators.compute(frame)

    def test_missing_volume_only_breaks_volume_indicators(self):
        frame = price_frame(30)
        frame.loc[22, "volume"] = float("nan")

        result = indicators.compute(frame)

        self.assertTrue(result["volume_avg_20"].iloc[:19].isna().all())
        self.assertTrue(result["volume_avg_20"].iloc[19:22].notna().all())
        self.assertTrue(result["volume_avg_20"].iloc[22:].isna().all())
        self.assertTrue(result["volume_ratio"].iloc[:19].isna().all())
        self.assertTrue(result["volume_ratio"].iloc[19:22].notna().all())
        self.assertTrue(result["volume_ratio"].iloc[22:].isna().all())
        # Price indicators are unaffected by a missing volume.
        self.assertTrue(result["sma_20"].iloc[19:].notna().all())
        self.assertTrue((result["rsi_14"].iloc[14:] == 100).all())
        self.assertTrue(result["macd"].notna().all())


class TestStoreIndicatorsEdgeCases(unittest.TestCase):
    def test_twenty_row_frame_stores_single_row_with_nan_sma_50(self):
        conn, _ = fake_conn()
        frame = indicators.compute(price_frame(20))

        with patch.object(indicators, "execute_values") as execute:
            count = indicators.store_indicators(conn, "AAPL", frame)

        self.assertEqual(count, 1)
        execute.assert_called_once()
        row = execute.call_args.args[2][0]
        self.assertAlmostEqual(row[2], sum(range(100, 120)) / 20)
        self.assertIsNone(row[3])  # sma_50 never fills in within 20 rows
        self.assertAlmostEqual(row[4], 100.0)  # rsi_14 on a rising series
        for value in row[5:]:
            self.assertIsInstance(value, float)

    def test_constant_prices_store_rows_with_undefined_rsi_as_none(self):
        conn, _ = fake_conn()
        frame = price_frame(25)
        frame["close"] = 100.0
        frame["volume"] = 500.0
        frame = indicators.compute(frame)

        with patch.object(indicators, "execute_values") as execute:
            count = indicators.store_indicators(conn, "AAPL", frame)

        self.assertEqual(count, 6)  # rows 19..24 have a filled sma_20
        for row in execute.call_args.args[2]:
            self.assertAlmostEqual(row[2], 100.0)  # sma_20
            self.assertIsNone(row[3])  # sma_50 still unfilled
            self.assertIsNone(row[4])  # rsi_14 undefined for flat prices
            self.assertEqual(row[5], 0.0)  # macd
            self.assertEqual(row[6], 0.0)  # macd_signal
            self.assertEqual(row[7], 0.0)  # macd_histogram
            self.assertAlmostEqual(row[12], 1.0)  # volume_ratio


    def test_zero_volume_frame_stores_rows_with_undefined_ratio_as_none(self):
        conn, _ = fake_conn()
        frame = price_frame(25)
        frame["volume"] = 0.0
        frame = indicators.compute(frame)

        with patch.object(indicators, "execute_values") as execute:
            count = indicators.store_indicators(conn, "AAPL", frame)

        self.assertEqual(count, 6)  # rows 19..24 have a filled sma_20
        for row, (_, source) in zip(
            execute.call_args.args[2], frame.iloc[19:].iterrows()
        ):
            self.assertAlmostEqual(row[2], source["sma_20"])  # rising closes
            self.assertEqual(row[11], 0.0)  # volume_avg_20 is a real zero
            self.assertIsNone(row[12])  # volume_ratio undefined (0 / 0)


class TestMainEdgeCases(unittest.TestCase):
    def test_zero_stored_rows_reported_in_summary(self):
        conn, _ = fake_conn()
        with (
            patch.object(indicators, "get_conn", return_value=conn),
            patch.object(indicators, "get_tickers", return_value=["tsla"]),
            patch.object(indicators, "fetch_prices", return_value=price_frame(10)),
            patch.object(indicators, "store_indicators", return_value=0),
            patch.object(sys, "argv", ["prog"]),
            patch("builtins.print") as output,
        ):
            result = indicators.main()

        self.assertEqual(result, 0)
        self.assertEqual(
            [call.args[0] for call in output.call_args_list],
            ["TSLA: 0 indicator rows", "Done. Stored 0 total indicator rows."],
        )
        conn.commit.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
