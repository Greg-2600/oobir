"""Offline coverage for market-data failures on data and AI routes.

The route handlers already have generic-exception tests; these tests exercise
the dedicated ``flow.MarketDataError`` branches so provider throttling and
transport failures keep mapping to HTTP 503 instead of being swallowed.
"""

import os
import sys
import unittest
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow
import flow_api


@pytest.fixture(autouse=True)
def _enable_ai_for_route_tests(monkeypatch):
    """AI routes are opt-in; these tests explicitly enable them."""
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    monkeypatch.delenv("OOBIR_LLM_BACKEND", raising=False)


class TestDataRouteMarketDataErrors(unittest.TestCase):
    """Data routes should propagate provider failures as HTTP 503."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    def _assert_market_data_error(self, path, target):
        with (
            patch("db.get_cached_data", return_value=None),
            patch("db.set_cached_data"),
            patch(target, side_effect=flow.MarketDataError("provider down")),
        ):
            response = self.client.get(path)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "provider down")

    def test_cached_data_routes_return_503_on_market_data_error(self):
        cases = [
            ("/api/calendar/AAPL", "flow.get_calendar"),
            ("/api/balance-sheet/AAPL", "flow.get_balance_sheet"),
            ("/api/income-stmt/AAPL", "flow.get_quarterly_income_stmt"),
            ("/api/news/AAPL", "flow.get_news"),
            ("/api/option-chain/AAPL", "flow.get_option_chain"),
            ("/api/recommendations/AAPL", "flow.get_recommendations"),
            (
                "/api/institutional-holders/AAPL",
                "flow.get_institutional_holders",
            ),
            (
                "/api/insider-transactions/AAPL",
                "flow.get_insider_transactions",
            ),
            (
                "/api/analyst-upgrades/AAPL",
                "flow.get_analyst_upgrades_downgrades",
            ),
            ("/api/trading-strategy/AAPL", "flow.get_trading_strategy"),
        ]
        for path, target in cases:
            with self.subTest(path=path):
                self._assert_market_data_error(path, target)

    def test_fundamentals_route_returns_503_on_market_data_error(self):
        with patch(
            "flow_api.get_fundamentals_payload",
            side_effect=flow.MarketDataError("provider down"),
        ):
            response = self.client.get("/api/fundamentals/AAPL")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "provider down")

    def test_screener_routes_return_503_on_market_data_error(self):
        cases = [
            (
                "/api/screen-undervalued",
                "flow.get_screen_undervalued_large_caps",
            ),
            ("/api/screener/money-flow", "flow.get_money_flow_stocks"),
            (
                "/api/screener/money-flow?period=month",
                "flow.get_money_flow_rows",
            ),
        ]
        for path, target in cases:
            with self.subTest(path=path):
                with (
                    patch("db.get_cached_data", return_value=None),
                    patch("db.set_cached_data"),
                    patch(
                        target,
                        side_effect=flow.MarketDataError("provider down"),
                    ),
                ):
                    response = self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["detail"], "provider down")

    def test_stock_snapshot_returns_503_on_market_data_error(self):
        with patch(
            "flow_api.get_fundamentals_payload",
            side_effect=flow.MarketDataError("provider down"),
        ):
            response = self.client.get("/api/stock-snapshot/AAPL")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "provider down")


class TestAiRouteMarketDataErrors(unittest.TestCase):
    """AI routes should propagate provider failures as HTTP 503."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    def _assert_market_data_error(self, path, target):
        with (
            patch("db.get_cached_data", return_value=None),
            patch("db.set_cached_data"),
            patch(target, side_effect=flow.MarketDataError("provider down")),
        ):
            response = self.client.get(path)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "provider down")

    def test_ai_analysis_routes_return_503_on_market_data_error(self):
        cases = [
            (
                "/api/ai/fundamental-analysis/AAPL",
                "flow.get_ai_fundamental_analysis",
            ),
            (
                "/api/ai/balance-sheet-analysis/AAPL",
                "flow.get_ai_balance_sheet_analysis",
            ),
            (
                "/api/ai/income-stmt-analysis/AAPL",
                "flow.get_ai_quarterly_income_stm_analysis",
            ),
            ("/api/ai/technical-analysis/AAPL", "flow.get_ai_technical_analysis"),
            (
                "/api/ai/action-recommendation/AAPL",
                "flow.get_ai_action_recommendation",
            ),
            (
                "/api/ai/action-recommendation-sentence/AAPL",
                "flow.get_ai_action_recommendation_sentence",
            ),
            (
                "/api/ai/action-recommendation-word/AAPL",
                "flow.get_ai_action_recommendation_single_word",
            ),
            ("/api/ai/full-report/AAPL", "flow.get_ai_full_report"),
        ]
        for path, target in cases:
            with self.subTest(path=path):
                self._assert_market_data_error(path, target)

    def test_news_sentiment_returns_503_on_market_data_error(self):
        self._assert_market_data_error(
            "/api/ai/news-sentiment/AAPL",
            "flow.get_ai_news_sentiment",
        )

    def test_news_sentiment_returns_500_on_unexpected_error(self):
        with (
            patch("db.get_cached_data", return_value=None),
            patch("db.set_cached_data"),
            patch(
                "flow.get_ai_news_sentiment",
                side_effect=RuntimeError("unexpected"),
            ),
        ):
            response = self.client.get("/api/ai/news-sentiment/AAPL")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["detail"], "Internal server error")
        self.assertNotIn("unexpected", response.text)
