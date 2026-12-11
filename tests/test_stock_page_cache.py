"""Offline cache-reuse tests for the default stock-page read routes.

The stock page asks for fundamentals, price history, the decision engine, and
the combined stock snapshot. Once the underlying data is cached, repeating the
same request must not run the data-access helpers or provider lookups again.
These tests count those calls with an in-memory cache stand-in, so they stay
deterministic and never touch SQLite, TimescaleDB, or yfinance.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api

FUNDAMENTALS = {
    "symbol": "AAPL",
    "sector": "Technology",
    "currentPrice": 100.0,
    "previousClose": 99.0,
    "trailingPE": 20.0,
    "dividendYield": 0.01,
    "returnOnEquity": 0.2,
}
PRICE_HISTORY = {
    "data": [
        {"Date": f"2024-01-{day:02d}", "Close": 100.0 + day / 10.0}
        for day in range(1, 61)
    ]
}


class _MemoryCache:
    """Minimal stand-in for the SQLite cache used by the routes."""

    def __init__(self):
        self.entries = {}

    def get(self, endpoint, symbol):
        return self.entries.get((endpoint, symbol))

    def set(self, endpoint, data, symbol, market_aware=True):
        self.entries[(endpoint, symbol)] = data
        return True


class TestRepeatedStockPageRequests(unittest.TestCase):
    """A repeated request for the same page must not recompute cached work."""

    def setUp(self):
        self.client = TestClient(flow_api.app)
        self.cache = _MemoryCache()

    def _cache_patches(self):
        return (
            patch("db.get_cached_data", side_effect=self.cache.get),
            patch("db.set_cached_data", side_effect=self.cache.set),
        )

    def test_fundamentals_repeated_request_uses_cache(self):
        provider = MagicMock(return_value=dict(FUNDAMENTALS))
        get_cached, set_cached = self._cache_patches()

        with (
            get_cached,
            set_cached,
            patch("db_timescale.get_conn", side_effect=RuntimeError("no database")),
            patch("flow.get_fundamentals", provider),
        ):
            first = self.client.get("/api/fundamentals/AAPL")
            second = self.client.get("/api/fundamentals/AAPL")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(provider.call_count, 1)

    def test_price_history_repeated_request_uses_cache(self):
        provider = MagicMock(return_value=PRICE_HISTORY)
        get_cached, set_cached = self._cache_patches()

        with (
            get_cached,
            set_cached,
            patch("db_timescale.get_conn", side_effect=RuntimeError("no database")),
            patch("flow.get_price_history", provider),
        ):
            first = self.client.get("/api/price-history/AAPL")
            second = self.client.get("/api/price-history/AAPL")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(provider.call_count, 1)

    def test_decision_engine_repeated_request_skips_payload_lookups(self):
        fundamentals = MagicMock(return_value=dict(FUNDAMENTALS))
        prices = MagicMock(return_value=PRICE_HISTORY)
        get_cached, set_cached = self._cache_patches()

        with (
            get_cached,
            set_cached,
            patch("flow_api.get_fundamentals_payload", fundamentals),
            patch("flow_api.get_price_history_payload", prices),
            patch("flow_api._prefetch_portfolio_market_data", return_value=None),
        ):
            first = self.client.get("/api/decision-engine/AAPL")
            second = self.client.get("/api/decision-engine/AAPL")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        fundamentals.assert_called_once_with("AAPL")
        prices.assert_called_once_with("AAPL")

    def test_decision_cache_key_ignores_portfolio_order(self):
        fundamentals = MagicMock(return_value=dict(FUNDAMENTALS))
        prices = MagicMock(return_value=PRICE_HISTORY)
        get_cached, set_cached = self._cache_patches()

        with (
            get_cached,
            set_cached,
            patch("flow_api.get_fundamentals_payload", fundamentals),
            patch("flow_api.get_price_history_payload", prices),
            patch("flow_api._prefetch_portfolio_market_data", return_value=None),
        ):
            first = flow_api.get_decision_engine_payload("AAPL", ["MSFT", "NVDA"])
            second = flow_api.get_decision_engine_payload("AAPL", ["NVDA", "MSFT"])

        self.assertEqual(first, second)
        self.assertEqual(
            self.cache.entries[("decision-engine:MSFT,NVDA", "AAPL")], first
        )
        # AAPL plus each of the two holdings, then no repeat for the same set.
        self.assertEqual(fundamentals.call_count, 3)
        self.assertEqual(prices.call_count, 3)

    def test_decision_engine_does_not_cache_a_partial_portfolio(self):
        def fundamentals(symbol):
            if symbol == "BAD":
                raise RuntimeError("lookup failed")
            return dict(FUNDAMENTALS)

        get_cached, set_cached = self._cache_patches()

        with (
            get_cached,
            set_cached,
            patch("flow_api.get_fundamentals_payload", side_effect=fundamentals),
            patch("flow_api.get_price_history_payload", return_value=PRICE_HISTORY),
            patch("flow_api._prefetch_portfolio_market_data", return_value=None),
            patch("db.set_cached_data") as cache_set,
        ):
            flow_api.get_decision_engine_payload("AAPL", ["BAD", "MSFT"])

        cache_set.assert_not_called()

    def test_snapshot_repeated_request_does_not_recompute_decision_engine(self):
        fundamentals = MagicMock(return_value=dict(FUNDAMENTALS))
        prices = MagicMock(return_value=PRICE_HISTORY)
        get_cached, set_cached = self._cache_patches()

        with (
            get_cached,
            set_cached,
            patch("flow_api.get_fundamentals_payload", fundamentals),
            patch("flow_api.get_price_history_payload", prices),
            patch(
                "flow_api.get_related_stocks_payload",
                return_value={"symbol": "AAPL", "related": []},
            ),
            patch("flow.get_news", return_value=[]),
            patch("flow.get_analyst_price_targets", return_value={}),
            patch("flow.get_calendar", return_value={}),
            patch("flow.get_option_chain", return_value={}),
        ):
            first = self.client.get("/api/stock-snapshot/AAPL")
            calls_after_first = fundamentals.call_count
            second = self.client.get("/api/stock-snapshot/AAPL")
            calls_after_second = fundamentals.call_count

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        # First request: the snapshot section plus the decision engine. The
        # second request reads the cached decision payload instead of calling
        # the fundamentals helper again.
        self.assertEqual(calls_after_first, 2)
        self.assertEqual(calls_after_second - calls_after_first, 1)


if __name__ == "__main__":
    unittest.main()
