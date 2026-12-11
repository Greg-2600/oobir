"""Offline cache-reuse tests for the related-stocks payload.

A related-stocks miss scans and scores every stored ticker, and the stock page
asks for the same payload on each visit. These tests use an in-memory cache
stand-in so they stay deterministic and never touch SQLite or TimescaleDB.
"""

import os
import sys
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api


def _row(ticker: str, price: float) -> dict:
    return {
        "ticker": ticker,
        "raw_info": {
            "symbol": ticker,
            "shortName": f"{ticker} Corp",
            "currentPrice": price,
            "previousClose": price - 1.0,
            "volume": 1_000_000,
            "dividendYield": 0.0,
        },
    }


class _MemoryCache:
    """Minimal stand-in for the SQLite cache used by the payload."""

    def __init__(self):
        self.entries = {}

    def get(self, endpoint, symbol):
        return self.entries.get((endpoint, symbol))

    def set(self, endpoint, data, symbol, market_aware=True):
        self.entries[(endpoint, symbol)] = data
        return True


class TestRelatedStocksCache(unittest.TestCase):
    """Repeated requests must not rescan the fundamentals universe."""

    def setUp(self):
        self.cache = _MemoryCache()
        self.conn = MagicMock()
        self.rows = [_row("AAPL", 100.0), _row("OK", 101.0)]

    def _patches(self):
        return [
            patch("db.get_cached_data", side_effect=self.cache.get),
            patch("db.set_cached_data", side_effect=self.cache.set),
            patch("db_timescale.get_conn", return_value=self.conn),
            patch(
                "db_timescale.fetch_related_fundamentals",
                return_value=self.rows,
            ),
        ]

    def test_repeated_request_reuses_payload_and_skips_query(self):
        with ExitStack() as stack:
            patches = [stack.enter_context(item) for item in self._patches()]
            get_conn = patches[2]
            fetch_related = patches[3]

            first = flow_api.get_related_stocks_payload("AAPL", 3, "MSFT,NVDA")
            second = flow_api.get_related_stocks_payload("AAPL", 3, "NVDA,MSFT")

        self.assertEqual(first, second)
        self.assertEqual([row["ticker"] for row in first["related"]], ["OK"])
        fetch_related.assert_called_once_with(self.conn)
        get_conn.assert_called_once()
        self.conn.close.assert_called_once()
        self.assertEqual(
            self.cache.entries[("related-stocks:3:AAPL,MSFT,NVDA", "AAPL")],
            first,
        )

    def test_different_limit_uses_a_separate_cache_entry(self):
        with ExitStack() as stack:
            patches = [stack.enter_context(item) for item in self._patches()]
            get_conn = patches[2]
            fetch_related = patches[3]

            flow_api.get_related_stocks_payload("AAPL", 1, "")
            flow_api.get_related_stocks_payload("AAPL", 2, "")

        self.assertEqual(fetch_related.call_count, 2)
        self.assertEqual(get_conn.call_count, 2)
        self.assertIn(("related-stocks:1:AAPL", "AAPL"), self.cache.entries)
        self.assertIn(("related-stocks:2:AAPL", "AAPL"), self.cache.entries)


if __name__ == "__main__":
    unittest.main()
