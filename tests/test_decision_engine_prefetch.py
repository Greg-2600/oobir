"""Offline tests for portfolio market-data prefetch in the decision engine."""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api


def _fundamentals(symbol: str, price: float) -> dict:
    return {
        "symbol": symbol,
        "sector": "Technology",
        "currentPrice": price,
        "previousClose": price - 1.0,
        "trailingPE": 20.0,
        "dividendYield": 0.01,
        "returnOnEquity": 0.2,
    }


def _price_history(price: float) -> dict:
    return {
        "data": [
            {"Date": f"2024-01-{day:02d}", "Close": price + day / 10.0}
            for day in range(1, 61)
        ]
    }


class TestPortfolioMarketDataPrefetch(unittest.TestCase):
    """The decision engine should bulk-load holdings on one connection."""

    def test_prefetch_uses_one_connection_and_bulk_queries(self):
        conn = MagicMock()
        rows = {
            "MSFT": {"ticker": "MSFT", "raw_info": _fundamentals("MSFT", 200.0)},
            "NVDA": {"ticker": "NVDA", "raw_info": _fundamentals("NVDA", 500.0)},
        }
        history = {
            "MSFT": _price_history(200.0)["data"],
            "NVDA": _price_history(500.0)["data"],
        }
        stored = {}

        def set_cached(endpoint, data, symbol):
            stored[(endpoint, symbol)] = data
            return True

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db_timescale.get_conn", return_value=conn) as get_conn,
            patch(
                "flow_api.db_timescale.fetch_latest_fundamentals_bulk",
                return_value=rows,
            ) as bulk_fundamentals,
            patch(
                "flow_api.db_timescale.fetch_price_history_bulk",
                return_value=history,
            ) as bulk_prices,
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db.set_cached_data", side_effect=set_cached),
        ):
            flow_api._prefetch_portfolio_market_data(["MSFT", "NVDA"])

        get_conn.assert_called_once()
        bulk_fundamentals.assert_called_once_with(conn, ["MSFT", "NVDA"])
        bulk_prices.assert_called_once_with(
            conn, ["MSFT", "NVDA"], limit=flow_api.PRICE_HISTORY_WINDOW
        )
        conn.close.assert_called_once()
        self.assertEqual(
            stored[("fundamentals", "MSFT")],
            flow_api._fundamentals_payload_from_db_row(rows["MSFT"], "MSFT"),
        )
        self.assertEqual(
            stored[("price-history", "NVDA")],
            _price_history(500.0),
        )

    def test_prefetch_skips_connection_when_holdings_are_warm(self):
        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db_timescale.get_conn") as get_conn,
            patch("flow_api.db.get_cached_data", return_value={"cached": True}),
        ):
            flow_api._prefetch_portfolio_market_data(["MSFT", "NVDA"])

        get_conn.assert_not_called()

    def test_prefetch_is_a_noop_when_database_is_unconfigured(self):
        with (
            patch("flow_api.db_timescale.is_configured", return_value=False),
            patch("flow_api.db_timescale.get_conn") as get_conn,
        ):
            flow_api._prefetch_portfolio_market_data(["MSFT"])

        get_conn.assert_not_called()

    def test_prefetch_failure_falls_back_without_raising(self):
        conn = MagicMock()

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db_timescale.get_conn", return_value=conn),
            patch(
                "flow_api.db_timescale.fetch_latest_fundamentals_bulk",
                side_effect=RuntimeError("database down"),
            ),
            patch(
                "flow_api.db_timescale.fetch_price_history_bulk",
                side_effect=RuntimeError("database down"),
            ),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api.db.set_cached_data") as set_cached,
        ):
            flow_api._prefetch_portfolio_market_data(["MSFT"])

        set_cached.assert_not_called()
        conn.close.assert_called_once()

    def test_prefetch_returns_when_connection_cannot_be_opened(self):
        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch(
                "flow_api.db_timescale.get_conn",
                side_effect=RuntimeError("database down"),
            ),
            patch("flow_api.db.set_cached_data") as set_cached,
        ):
            flow_api._prefetch_portfolio_market_data(["MSFT"])

        set_cached.assert_not_called()

    def test_prefetch_skips_missing_and_empty_rows_and_isolates_errors(self):
        conn = MagicMock()
        rows = {
            "MSFT": {"ticker": "MSFT", "raw_info": {"currentPrice": 200.0}},
            "BAD": {"ticker": "BAD"},
        }
        history = {
            "MSFT": _price_history(200.0)["data"],
            "MISSING": _price_history(300.0)["data"],
            "BAD": [],
        }
        stored = {}

        def convert(row, symbol):
            if symbol == "BAD":
                raise ValueError("corrupt row")
            return {"symbol": symbol}

        def set_cached(endpoint, data, symbol):
            stored[(endpoint, symbol)] = data

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db_timescale.get_conn", return_value=conn),
            patch(
                "flow_api.db_timescale.fetch_latest_fundamentals_bulk",
                return_value=rows,
            ),
            patch(
                "flow_api.db_timescale.fetch_price_history_bulk",
                return_value=history,
            ),
            patch("flow_api.db.get_cached_data", return_value=None),
            patch("flow_api._fundamentals_payload_from_db_row", side_effect=convert),
            patch("flow_api.db.set_cached_data", side_effect=set_cached),
        ):
            flow_api._prefetch_portfolio_market_data(["MSFT", "MISSING", "BAD"])

        self.assertEqual(stored[("fundamentals", "MSFT")], {"symbol": "MSFT"})
        self.assertNotIn(("fundamentals", "MISSING"), stored)
        self.assertNotIn(("fundamentals", "BAD"), stored)
        self.assertIn(("price-history", "MSFT"), stored)
        self.assertIn(("price-history", "MISSING"), stored)
        self.assertNotIn(("price-history", "BAD"), stored)

    def test_decision_payload_matches_per_symbol_path(self):
        holdings = ["MSFT", "NVDA"]
        fundamentals = {
            "AAPL": _fundamentals("AAPL", 100.0),
            "MSFT": _fundamentals("MSFT", 200.0),
            "NVDA": _fundamentals("NVDA", 500.0),
        }
        histories = {
            "AAPL": _price_history(100.0),
            "MSFT": _price_history(200.0),
            "NVDA": _price_history(500.0),
        }

        with (
            patch(
                "flow_api.get_fundamentals_payload",
                side_effect=lambda symbol: fundamentals[symbol],
            ),
            patch(
                "flow_api.get_price_history_payload",
                side_effect=lambda symbol: histories[symbol],
            ),
            patch(
                "flow_api._prefetch_portfolio_market_data",
                return_value=None,
            ),
        ):
            expected = flow_api.get_decision_engine_payload("AAPL", holdings)

        stored = {
            ("fundamentals", symbol): fundamentals[symbol] for symbol in fundamentals
        }
        stored.update(
            {("price-history", symbol): histories[symbol] for symbol in histories}
        )
        rows = {
            symbol: {"ticker": symbol, "raw_info": fundamentals[symbol]}
            for symbol in holdings
        }
        bulk_history = {symbol: histories[symbol]["data"] for symbol in holdings}

        def get_cached(endpoint, symbol):
            return stored.get((endpoint, symbol))

        def set_cached(endpoint, data, symbol):
            stored[(endpoint, symbol)] = data
            return True

        with (
            patch("flow_api.db_timescale.is_configured", return_value=True),
            patch("flow_api.db_timescale.get_conn", return_value=MagicMock()),
            patch(
                "flow_api.db_timescale.fetch_latest_fundamentals_bulk",
                return_value=rows,
            ),
            patch(
                "flow_api.db_timescale.fetch_price_history_bulk",
                return_value=bulk_history,
            ),
            patch("flow_api.db.get_cached_data", side_effect=get_cached),
            patch("flow_api.db.set_cached_data", side_effect=set_cached),
        ):
            actual = flow_api.get_decision_engine_payload("AAPL", holdings)

        self.assertEqual(actual, expected)

    def test_decision_engine_opens_one_connection_for_a_full_portfolio(self):
        holdings = [f"H{index:02d}" for index in range(12)]
        fundamentals = {
            "AAPL": _fundamentals("AAPL", 100.0),
            **{
                symbol: _fundamentals(symbol, 100.0 + index)
                for index, symbol in enumerate(holdings, start=1)
            },
        }
        histories = {
            "AAPL": _price_history(100.0),
            **{
                symbol: _price_history(100.0 + index)
                for index, symbol in enumerate(holdings, start=1)
            },
        }
        rows = {
            symbol: {"ticker": symbol, "raw_info": fundamentals[symbol]}
            for symbol in holdings
        }
        bulk_history = {symbol: histories[symbol]["data"] for symbol in holdings}

        def run(prefetch):
            conn = MagicMock()
            count = 0
            stored = {
                ("fundamentals", "AAPL"): fundamentals["AAPL"],
                ("price-history", "AAPL"): histories["AAPL"],
            }

            def get_conn():
                nonlocal count
                count += 1
                return conn

            def get_cached(endpoint, symbol):
                return stored.get((endpoint, symbol))

            def set_cached(endpoint, data, symbol):
                stored[(endpoint, symbol)] = data
                return True

            with (
                patch("flow_api.db_timescale.is_configured", return_value=True),
                patch("flow_api.db_timescale.get_conn", side_effect=get_conn),
                patch(
                    "flow_api.db_timescale.fetch_latest_fundamentals",
                    side_effect=lambda _conn, symbol: rows[symbol],
                ),
                patch(
                    "flow_api.db_timescale.fetch_price_history",
                    side_effect=lambda _conn, symbol, limit=None: histories[symbol][
                        "data"
                    ],
                ),
                patch(
                    "flow_api.db_timescale.fetch_latest_fundamentals_bulk",
                    return_value=rows,
                ),
                patch(
                    "flow_api.db_timescale.fetch_price_history_bulk",
                    return_value=bulk_history,
                ),
                patch("flow_api.db.get_cached_data", side_effect=get_cached),
                patch("flow_api.db.set_cached_data", side_effect=set_cached),
                patch.object(
                    flow_api,
                    "_prefetch_portfolio_market_data",
                    side_effect=flow_api._prefetch_portfolio_market_data
                    if prefetch
                    else lambda _tickers: None,
                ),
            ):
                payload = flow_api.get_decision_engine_payload("AAPL", holdings)

            return payload, count

        before, before_connections = run(prefetch=False)
        after, after_connections = run(prefetch=True)

        self.assertEqual(after, before)
        self.assertEqual(before_connections, len(holdings) * 2)
        self.assertEqual(after_connections, 1)


if __name__ == "__main__":
    unittest.main()
