"""Offline coverage for remaining flow.py error-handling branches.

These tests exercise the provider-import fallbacks, the multi-day money-flow
fallback when no rows are available, and balance-sheet rounding failures. All
market-data access is mocked; no network or model calls are made.
"""

import builtins
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow


class _Unfloatable:
    """Value that is not None but cannot be converted to a float."""

    def __float__(self):
        raise TypeError("not a float")


class TestMarketDataErrorTypeFallbacks(unittest.TestCase):
    """Missing optional provider packages must degrade to empty tuples."""

    def test_import_failures_yield_empty_exception_tuples(self):
        real_import = builtins.__import__
        blocked = {"yfinance.exceptions", "requests", "curl_cffi"}

        def fake_import(name, *args, **kwargs):
            if name in blocked:
                raise ImportError(f"blocked {name}")
            return real_import(name, *args, **kwargs)

        with (
            patch.object(flow, "_MARKET_DATA_ERROR_TYPES", None),
            patch("builtins.__import__", side_effect=fake_import),
        ):
            rate_limit, http_errors, transport_errors = flow._market_data_error_types()

        self.assertEqual(rate_limit, ())
        self.assertEqual(http_errors, ())
        self.assertEqual(transport_errors, ())


class TestMoneyFlowFallback(unittest.TestCase):
    """The period screener falls back to None when row collection fails."""

    @patch.object(flow, "get_money_flow_rows", return_value=None)
    def test_period_money_flow_returns_none_when_rows_unavailable(self, _rows):
        self.assertIsNone(flow.get_money_flow_stocks("week", "in", limit=5))


class TestBalanceSheetRoundingFallback(unittest.TestCase):
    """Unfloatable balance-sheet values are skipped instead of raising."""

    @patch.object(flow, "_safe_float", return_value=_Unfloatable())
    def test_unfloatable_metric_is_skipped(self, _safe_float):
        metrics, period = flow._summarize_balance_sheet_for_prompt({"Total Assets": 1})

        self.assertIsNone(metrics)
        self.assertEqual(period, "latest")


if __name__ == "__main__":
    unittest.main()
