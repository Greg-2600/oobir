"""Offline tests for the Stooq price-history fallback provider."""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow
import flow_api
import market_data_fallback

STOOQ_CSV = """Date,Open,High,Low,Close,Volume
2024-01-02,10.0,11.0,9.5,10.5,1000
2024-01-03,10.5,12.0,10.0,11.5,1500
2024-01-04,11.5,12.5,11.0,12.0,2000
"""


class TestStooqSymbolMapping(unittest.TestCase):
    def test_plain_us_ticker_is_lowercased_and_suffixed(self):
        self.assertEqual(market_data_fallback._stooq_symbol("aapl"), "aapl.us")
        self.assertEqual(market_data_fallback._stooq_symbol("BRK-B"), "brk-b.us")

    def test_unsupported_symbols_are_rejected(self):
        for symbol in ("", "BTC-USD", "^GSPC", "AAPL/../x", "A" * 21):
            self.assertIsNone(market_data_fallback._stooq_symbol(symbol))


class TestStooqParsing(unittest.TestCase):
    def test_csv_rows_use_the_api_price_history_shape(self):
        rows = market_data_fallback._parse_stooq_csv(STOOQ_CSV)

        self.assertEqual(len(rows), 3)
        self.assertEqual(
            rows[0],
            {
                "Date": "2024-01-02",
                "Open": 10.0,
                "High": 11.0,
                "Low": 9.5,
                "Close": 10.5,
                "Volume": 1000.0,
                "Dividends": 0.0,
                "Stock Splits": 0.0,
            },
        )

    def test_invalid_or_empty_payload_has_no_rows(self):
        self.assertEqual(market_data_fallback._parse_stooq_csv("No data"), [])
        self.assertEqual(market_data_fallback._parse_stooq_csv(""), [])
        self.assertEqual(
            market_data_fallback._parse_stooq_csv("Date,Open,High,Low,Close\n"),
            [],
        )

    def test_rows_without_a_close_are_skipped(self):
        rows = market_data_fallback._parse_stooq_csv(
            "Date,Open,High,Low,Close,Volume\n2024-01-02,1,2,0.5,,10\n"
        )
        self.assertEqual(rows, [])

    def test_missing_and_non_numeric_closes_are_not_numbers(self):
        self.assertIsNone(market_data_fallback._number(None))
        self.assertIsNone(market_data_fallback._number("N/A"))
        rows = market_data_fallback._parse_stooq_csv(
            "Date,Open,High,Low,Close,Volume\n2024-01-02,1,2,0.5,N/A,10\n"
        )
        self.assertEqual(rows, [])


class TestFetchPriceHistory(unittest.TestCase):
    @patch("market_data_fallback.requests.get")
    def test_fetch_returns_recent_rows_and_uses_a_timeout(self, mock_get):
        mock_get.return_value = MagicMock(text=STOOQ_CSV)

        rows = market_data_fallback.fetch_price_history("AAPL", max_rows=2)

        self.assertEqual([row["Close"] for row in rows], [11.5, 12.0])
        mock_get.assert_called_once_with(
            market_data_fallback.STOOQ_CSV_URL,
            params={"s": "aapl.us", "i": "d"},
            timeout=market_data_fallback.STOOQ_TIMEOUT_SECONDS,
        )

    @patch("market_data_fallback.requests.get")
    def test_unsupported_symbol_does_not_call_the_provider(self, mock_get):
        self.assertIsNone(market_data_fallback.fetch_price_history("BTC-USD"))
        mock_get.assert_not_called()

    @patch("market_data_fallback.requests.get")
    def test_request_failure_returns_none(self, mock_get):
        mock_get.side_effect = RuntimeError("network down")

        self.assertIsNone(market_data_fallback.fetch_price_history("AAPL"))

    @patch("market_data_fallback.requests.get")
    def test_empty_provider_response_returns_none(self, mock_get):
        mock_get.return_value = MagicMock(text="No data")

        self.assertIsNone(market_data_fallback.fetch_price_history("AAPL"))


class TestPriceHistoryRouteFallback(unittest.TestCase):
    @patch("db.set_cached_data")
    @patch("db.get_stale_cached_data", return_value=None)
    @patch("db.get_cached_data", return_value=None)
    @patch("flow.get_price_history", side_effect=flow.MarketDataError("rate limited"))
    @patch("db_timescale.get_conn", side_effect=RuntimeError("db offline"))
    @patch("flow_api.market_data_fallback.fetch_price_history")
    def test_route_uses_fallback_when_cache_and_yfinance_fail(
        self, mock_fallback, _mock_conn, _mock_history, _mock_get, _mock_stale, mock_set
    ):
        mock_fallback.return_value = [
            {"Date": "2024-01-02", "Close": 10.5, "Volume": 1000.0}
        ]

        result = flow_api.get_price_history_payload("AAPL")

        self.assertEqual(result["data"][0]["Close"], 10.5)
        mock_fallback.assert_called_once_with(
            "AAPL", max_rows=flow_api.PRICE_HISTORY_WINDOW
        )
        mock_set.assert_called_once_with("price-history", result, "AAPL")

    @patch("db.get_stale_cached_data", return_value=None)
    @patch("db.get_cached_data", return_value=None)
    @patch("flow.get_price_history", side_effect=flow.MarketDataError("unreachable"))
    @patch("db_timescale.get_conn", side_effect=RuntimeError("db offline"))
    @patch("flow_api.market_data_fallback.fetch_price_history", return_value=None)
    def test_route_keeps_market_data_error_when_fallback_fails(
        self, _mock_fallback, _mock_conn, _mock_history, _mock_get, _mock_stale
    ):
        with self.assertRaises(flow.MarketDataError):
            flow_api.get_price_history_payload("AAPL")

    @patch("db.set_cached_data")
    @patch("db.get_stale_cached_data")
    @patch("db.get_cached_data", return_value=None)
    @patch("flow.get_price_history", side_effect=flow.MarketDataError("rate limited"))
    @patch("db_timescale.get_conn", side_effect=RuntimeError("db offline"))
    @patch("flow_api.market_data_fallback.fetch_price_history")
    def test_stale_cache_takes_precedence_over_fallback(
        self, mock_fallback, _mock_conn, _mock_history, _mock_get, mock_stale, _mock_set
    ):
        mock_stale.return_value = {"data": [{"Date": "2023-12-29", "Close": 9.0}]}

        result = flow_api.get_price_history_payload("AAPL")

        self.assertEqual(result["data"][0]["Close"], 9.0)
        mock_fallback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
