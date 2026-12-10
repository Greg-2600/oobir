"""Offline unit tests for scripts/fetch_historical_price.py.

yfinance is replaced with an in-memory stub and the output directory is
redirected to a temporary path, so no network or repository files are touched.
"""

import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yfinance as yf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import fetch_historical_price as fetcher


class TestFetchHistory(unittest.TestCase):
    def test_returns_table_json_from_max_period(self):
        table = {
            "schema": {"fields": [{"name": "Close"}]},
            "data": [{"Close": 190.5}],
        }
        with patch.object(fetcher.yf, "Ticker") as ticker_cls:
            ticker_cls.return_value.history.return_value.empty = False
            ticker_cls.return_value.history.return_value.to_json.return_value = (
                json.dumps(table)
            )
            payload = fetcher.fetch_history("AAPL")

        ticker_cls.assert_called_once_with("AAPL")
        ticker_cls.return_value.history.assert_called_once_with(period="max")
        ticker_cls.return_value.history.return_value.to_json.assert_called_once_with(
            orient="table"
        )
        self.assertEqual(payload, table)

    def test_empty_history_raises_value_error(self):
        with patch.object(fetcher.yf, "Ticker") as ticker_cls:
            ticker_cls.return_value.history.return_value.empty = True
            with self.assertRaisesRegex(
                ValueError,
                "No historical data returned for ticker 'MSFT'",
            ):
                fetcher.fetch_history("MSFT")

    def test_none_history_raises_value_error(self):
        with patch.object(fetcher.yf, "Ticker") as ticker_cls:
            ticker_cls.return_value.history.return_value = None
            with self.assertRaisesRegex(
                ValueError,
                "No historical data returned for ticker 'GOOG'",
            ):
                fetcher.fetch_history("GOOG")


class TestMain(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.output_dir = self.root / "historical_data"

    def tearDown(self):
        self.tmp_dir.cleanup()

    def run_main(self, argv, fetch):
        with (
            patch.object(sys, "argv", argv),
            patch.object(
                fetcher,
                "Path",
                lambda *args, **kwargs: self.root / "nested" / "script.py",
            ),
            patch.object(fetcher, "fetch_history", side_effect=fetch),
            patch("builtins.print") as output,
        ):
            result = fetcher.main()
        return result, [call.args[0] for call in output.call_args_list]

    def test_writes_normalized_tickers_and_skips_blanks(self):
        def fake_fetch(ticker):
            return {"data": [{"ticker": ticker}, {"ticker": ticker}]}

        result, printed = self.run_main(["prog", " aapl ", "", "msft"], fake_fetch)

        aapl_path = self.output_dir / "AAPL_price_history_all.json"
        msft_path = self.output_dir / "MSFT_price_history_all.json"
        self.assertEqual(result, 0)
        self.assertEqual(
            printed,
            [
                f"Saved AAPL history (2 rows) to {aapl_path}",
                f"Saved MSFT history (2 rows) to {msft_path}",
                "History fetch summary: 2 success, 0 errors",
            ],
        )
        for ticker in ("AAPL", "MSFT"):
            path = self.output_dir / f"{ticker}_price_history_all.json"
            self.assertTrue(path.is_file())
            self.assertEqual(
                json.loads(path.read_text()),
                {"data": [{"ticker": ticker}, {"ticker": ticker}]},
            )

    def test_payload_without_data_reports_zero_rows(self):
        result, printed = self.run_main(["prog", "aapl"], lambda ticker: {})

        aapl_path = self.output_dir / "AAPL_price_history_all.json"
        self.assertEqual(result, 0)
        self.assertEqual(
            printed,
            [
                f"Saved AAPL history (0 rows) to {aapl_path}",
                "History fetch summary: 1 success, 0 errors",
            ],
        )

    def test_errors_are_reported_and_do_not_stop_remaining_tickers(self):
        def fake_fetch(ticker):
            if ticker == "BAD":
                raise ValueError("boom")
            return {"data": [{"ticker": ticker}]}

        result, printed = self.run_main(["prog", "bad", "good"], fake_fetch)

        good_path = self.output_dir / "GOOD_price_history_all.json"
        self.assertEqual(result, 0)
        self.assertEqual(
            printed,
            [
                "Error fetching BAD: boom",
                f"Saved GOOD history (1 rows) to {good_path}",
                "History fetch summary: 1 success, 1 errors",
            ],
        )
        self.assertFalse((self.output_dir / "BAD_price_history_all.json").exists())

    def test_all_failures_return_one_and_still_create_output_dir(self):
        def fake_fetch(ticker):
            raise ValueError("nope")

        result, printed = self.run_main(["prog", "aapl"], fake_fetch)

        self.assertEqual(result, 1)
        self.assertEqual(
            printed,
            [
                "Error fetching AAPL: nope",
                "History fetch summary: 0 success, 1 errors",
            ],
        )
        self.assertTrue(self.output_dir.is_dir())
        self.assertEqual(list(self.output_dir.iterdir()), [])

    def test_blank_tickers_only_return_one_without_fetching(self):
        result, printed = self.run_main(["prog", "  ", ""], lambda ticker: {})

        self.assertEqual(result, 1)
        self.assertEqual(printed, ["History fetch summary: 0 success, 0 errors"])
        self.assertTrue(self.output_dir.is_dir())

    def test_rejects_tickers_that_could_escape_the_output_directory(self):
        def fake_fetch(ticker):
            raise AssertionError(f"fetch must not run for unsafe ticker {ticker}")

        result, printed = self.run_main(["prog", "../../etc/passwd"], fake_fetch)

        self.assertEqual(result, 1)
        self.assertEqual(
            printed,
            [
                "Error fetching ../../ETC/PASSWD: invalid ticker symbol",
                "History fetch summary: 0 success, 1 errors",
            ],
        )
        self.assertEqual(list(self.output_dir.iterdir()), [])

    def test_script_entrypoint_exits_nonzero_when_fetch_fails(self):
        with (
            patch.object(sys, "argv", ["prog", "aapl"]),
            patch.object(yf, "Ticker") as ticker_cls,
            patch("builtins.print") as output,
            patch.dict(sys.modules),
            self.assertRaises(SystemExit) as raised,
        ):
            ticker_cls.return_value.history.return_value.empty = True
            sys.modules.pop("scripts.fetch_historical_price", None)
            runpy.run_module("scripts.fetch_historical_price", run_name="__main__")

        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(
            output.call_args_list[0].args[0],
            "Error fetching AAPL: No historical data returned for ticker 'AAPL'",
        )


if __name__ == "__main__":
    unittest.main()
