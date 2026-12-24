"""Offline tests for resilient market-data fallback providers.

Covers provider exceptions, malformed provider payloads, invalid provider
entries, and Stooq transport/parsing failures without leaking exception
details or payload contents into warning logs.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import market_data_fallback

ROWS = [{"Date": "2024-01-02", "Close": 10.5, "Volume": 1000.0}]
SECRET = "secret-provider-token-do-not-log"


def _provider(name, fetch):
    return market_data_fallback.PriceHistoryProvider(name, fetch)


class TestProviderFailureHandling(unittest.TestCase):
    def test_provider_exception_is_logged_without_details_and_falls_back(self):
        def broken(_symbol, _max_rows):
            raise RuntimeError(f"upstream failed with {SECRET}")

        with self.assertLogs(market_data_fallback.logger, level="WARNING") as logs:
            rows = market_data_fallback.fetch_price_history(
                "AAPL",
                providers=[
                    _provider("broken", broken),
                    _provider("healthy", lambda _s, _m: ROWS),
                ],
            )

        output = "\n".join(logs.output)
        self.assertEqual(rows, ROWS)
        self.assertIn("broken", output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn(SECRET, output)

    def test_invalid_provider_entries_do_not_break_the_chain(self):
        class BadProvider:
            name = 123
            fetch = "not-callable"

        with self.assertLogs(market_data_fallback.logger, level="WARNING") as logs:
            rows = market_data_fallback.fetch_price_history(
                "AAPL",
                providers=[
                    None,
                    object(),
                    BadProvider(),
                    _provider("healthy", lambda _s, _m: ROWS),
                ],
            )

        output = "\n".join(logs.output)
        self.assertEqual(rows, ROWS)
        self.assertIn("invalid", output)
        self.assertNotIn("not-callable", output)

    def test_malformed_payloads_fall_back_without_logging_payload_contents(self):
        malformed_payloads = [
            f"not-a-list-{SECRET}",
            {"Date": "2024-01-02", "Close": SECRET},
            [{"Date": "2024-01-02", "Close": SECRET}],
            [{"Date": "2024-01-02"}],
            [{"Close": 10.5}],
            [{"Date": "", "Close": 10.5}],
            [None],
            [["not", "a", "dict"]],
            ({"Date": "2024-01-02", "Close": 10.5},),
            (row for row in ROWS),
        ]

        for payload in malformed_payloads:
            with self.subTest(payload_type=type(payload).__name__):
                with self.assertLogs(
                    market_data_fallback.logger, level="WARNING"
                ) as logs:
                    rows = market_data_fallback.fetch_price_history(
                        "AAPL",
                        providers=[
                            _provider("malformed", lambda _s, _m, p=payload: p),
                            _provider("healthy", lambda _s, _m: ROWS),
                        ],
                    )

                output = "\n".join(logs.output)
                self.assertEqual(rows, ROWS)
                self.assertIn("malformed", output)
                self.assertNotIn(SECRET, output)

    def test_none_and_empty_payloads_are_clean_misses(self):
        for payload in (None, []):
            with self.subTest(payload=payload):
                rows = market_data_fallback.fetch_price_history(
                    "AAPL",
                    providers=[
                        _provider("empty", lambda _s, _m, p=payload: p),
                        _provider("healthy", lambda _s, _m: ROWS),
                    ],
                )
                self.assertEqual(rows, ROWS)

    def test_non_string_provider_name_is_rejected(self):
        with self.assertRaises(ValueError):
            market_data_fallback.register_price_history_provider(
                _provider(123, lambda _s, _m: ROWS)
            )


class TestStooqFailureHandling(unittest.TestCase):
    @patch("market_data_fallback.requests.get")
    def test_request_exception_logs_without_details(self, mock_get):
        mock_get.side_effect = RuntimeError(f"request failed {SECRET}")

        with self.assertLogs(market_data_fallback.logger, level="WARNING") as logs:
            rows = market_data_fallback.fetch_price_history("AAPL")

        output = "\n".join(logs.output)
        self.assertIsNone(rows)
        self.assertIn("RuntimeError", output)
        self.assertNotIn(SECRET, output)

    @patch("market_data_fallback.requests.get")
    def test_status_error_logs_without_details(self, mock_get):
        response = MagicMock(text="Date,Close\n2024-01-02,10.5\n")
        response.raise_for_status.side_effect = ValueError(f"bad status {SECRET}")
        mock_get.return_value = response

        with self.assertLogs(market_data_fallback.logger, level="WARNING") as logs:
            rows = market_data_fallback.fetch_price_history("AAPL")

        output = "\n".join(logs.output)
        self.assertIsNone(rows)
        self.assertIn("ValueError", output)
        self.assertNotIn(SECRET, output)

    @patch("market_data_fallback.requests.get")
    def test_non_text_payload_returns_no_rows(self, mock_get):
        for text in (None, b"Date,Close\n2024-01-02,10.5\n", 123):
            with self.subTest(text=text):
                mock_get.return_value = MagicMock(text=text)
                with self.assertLogs(
                    market_data_fallback.logger, level="WARNING"
                ) as logs:
                    rows = market_data_fallback.fetch_price_history("AAPL")
                self.assertIsNone(rows)
                self.assertIn("malformed", "\n".join(logs.output))

    @patch("market_data_fallback.requests.get")
    def test_parser_exception_is_contained_and_not_logged_in_detail(self, mock_get):
        mock_get.return_value = MagicMock(text="Date,Close\n2024-01-02,10.5\n")

        with (
            patch.object(
                market_data_fallback,
                "_parse_stooq_csv",
                side_effect=RuntimeError(f"parse failed {SECRET}"),
            ),
            self.assertLogs(market_data_fallback.logger, level="WARNING") as logs,
        ):
            rows = market_data_fallback.fetch_price_history("AAPL")

        output = "\n".join(logs.output)
        self.assertIsNone(rows)
        self.assertIn("RuntimeError", output)
        self.assertNotIn(SECRET, output)

    def test_malformed_csv_does_not_raise(self):
        oversized_field = 'Date,Close\n"' + "x" * 200000 + '",10.5\n'
        self.assertEqual(market_data_fallback._parse_stooq_csv(oversized_field), [])
        self.assertEqual(market_data_fallback._parse_stooq_csv(None), [])


if __name__ == "__main__":
    unittest.main()
