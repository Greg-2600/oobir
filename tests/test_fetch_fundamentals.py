"""Offline unit tests for scripts/fetch_fundamentals.py.

yfinance is replaced with an in-memory stub and the output directory is
redirected to a temporary path, so no network or repository files are touched.
"""

import json
import os
import runpy
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import yfinance as yf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import fetch_fundamentals as fetcher

FIXED_NOW = datetime(2024, 1, 5, 12, 0, tzinfo=UTC)


class FixedDateTime(datetime):
    """Drop-in replacement for the module datetime with a frozen clock."""

    @classmethod
    def now(cls, tz=None):
        return FIXED_NOW if tz is None else FIXED_NOW.astimezone(tz)


class TestFetchFundamentals(unittest.TestCase):
    def test_returns_info_with_utc_fetch_timestamp(self):
        info = {"regularMarketPrice": 190.5, "shortName": "Apple Inc."}
        with (
            patch.object(fetcher.yf, "Ticker") as ticker_cls,
            patch.object(fetcher, "datetime", FixedDateTime),
        ):
            ticker_cls.return_value.info = info
            payload = fetcher.fetch_fundamentals("AAPL")

        ticker_cls.assert_called_once_with("AAPL")
        self.assertIs(payload, info)
        self.assertEqual(payload["regularMarketPrice"], 190.5)
        self.assertEqual(payload["_fetched_at"], FIXED_NOW.isoformat())

    def test_missing_or_empty_info_raises_value_error(self):
        for info in (None, {}, {"regularMarketPrice": None}):
            with (
                self.subTest(info=info),
                patch.object(fetcher.yf, "Ticker") as ticker_cls,
                self.assertRaisesRegex(
                    ValueError,
                    "No fundamental data returned for 'MSFT'",
                ),
            ):
                ticker_cls.return_value.info = info
                fetcher.fetch_fundamentals("MSFT")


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
            patch.object(fetcher, "fetch_fundamentals", side_effect=fetch),
            patch("builtins.print") as output,
        ):
            result = fetcher.main()
        return result, [call.args[0] for call in output.call_args_list]

    def test_writes_normalized_tickers_and_skips_blanks(self):
        def fake_fetch(ticker):
            return {"regularMarketPrice": 1.0, "ticker": ticker}

        result, printed = self.run_main(["prog", " aapl ", "", "msft"], fake_fetch)

        self.assertEqual(result, 0)
        self.assertEqual(
            printed,
            [
                f"Saved AAPL fundamentals to {self.output_dir / 'AAPL_fundamentals.json'}",
                f"Saved MSFT fundamentals to {self.output_dir / 'MSFT_fundamentals.json'}",
                "Fundamentals fetch summary: 2 success, 0 errors",
            ],
        )
        for ticker in ("AAPL", "MSFT"):
            path = self.output_dir / f"{ticker}_fundamentals.json"
            self.assertTrue(path.is_file())
            self.assertEqual(
                json.loads(path.read_text()),
                {"regularMarketPrice": 1.0, "ticker": ticker},
            )

    def test_errors_are_reported_and_do_not_stop_remaining_tickers(self):
        def fake_fetch(ticker):
            if ticker == "BAD":
                raise ValueError("boom")
            return {"regularMarketPrice": 2.0}

        result, printed = self.run_main(["prog", "bad", "good"], fake_fetch)

        self.assertEqual(result, 0)
        self.assertEqual(
            printed,
            [
                "Error fetching BAD: boom",
                f"Saved GOOD fundamentals to {self.output_dir / 'GOOD_fundamentals.json'}",
                "Fundamentals fetch summary: 1 success, 1 errors",
            ],
        )
        self.assertFalse((self.output_dir / "BAD_fundamentals.json").exists())

    def test_all_failures_return_one_and_still_create_output_dir(self):
        def fake_fetch(ticker):
            raise ValueError("nope")

        result, printed = self.run_main(["prog", "aapl"], fake_fetch)

        self.assertEqual(result, 1)
        self.assertEqual(
            printed,
            [
                "Error fetching AAPL: nope",
                "Fundamentals fetch summary: 0 success, 1 errors",
            ],
        )
        self.assertTrue(self.output_dir.is_dir())
        self.assertEqual(list(self.output_dir.iterdir()), [])

    def test_rejects_tickers_that_could_escape_the_output_directory(self):
        def fake_fetch(ticker):
            raise AssertionError(f"fetch must not run for unsafe ticker {ticker}")

        result, printed = self.run_main(["prog", "../../etc/passwd"], fake_fetch)

        self.assertEqual(result, 1)
        self.assertEqual(
            printed,
            [
                "Error fetching ../../ETC/PASSWD: invalid ticker symbol",
                "Fundamentals fetch summary: 0 success, 1 errors",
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
            ticker_cls.return_value.info = {}
            sys.modules.pop("scripts.fetch_fundamentals", None)
            runpy.run_module("scripts.fetch_fundamentals", run_name="__main__")

        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(
            output.call_args_list[0].args[0],
            "Error fetching AAPL: No fundamental data returned for 'AAPL'",
        )


if __name__ == "__main__":
    unittest.main()
