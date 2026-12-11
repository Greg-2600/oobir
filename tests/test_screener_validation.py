"""Validation tests for screener query parameters.

The screeners must reject malformed periods, directions, limits, and numeric
thresholds before they touch the cache, the database, or a market-data
provider. All tests are offline and use mocked dependencies.
"""

import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import flow_api


def _mock_db_connection():
    """Return a connection whose cursor yields no rows."""
    cursor = MagicMock()
    cursor.fetchall.return_value = []
    conn = MagicMock()
    conn.cursor.return_value.__enter__ = MagicMock(return_value=cursor)
    conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
    return conn


class TestMoneyFlowScreenerValidation(unittest.TestCase):
    """Validate the money-flow screener's period, direction, and limit."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("db.get_cached_data")
    @patch("flow_api._call_flow")
    def test_invalid_period_is_422(self, mock_call_flow, mock_get_cache):
        response = self.client.get(
            "/api/screener/money-flow?period=decade&direction=in"
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("period must be one of", response.json()["detail"])
        mock_call_flow.assert_not_called()
        mock_get_cache.assert_not_called()

    @patch("db.get_cached_data")
    @patch("flow_api._call_flow")
    def test_empty_period_is_422(self, mock_call_flow, mock_get_cache):
        response = self.client.get("/api/screener/money-flow?period=&direction=in")

        self.assertEqual(response.status_code, 422)
        self.assertIn("period must be one of", response.json()["detail"])
        mock_call_flow.assert_not_called()
        mock_get_cache.assert_not_called()

    @patch("db.get_cached_data")
    @patch("flow_api._call_flow")
    def test_invalid_direction_is_422(self, mock_call_flow, mock_get_cache):
        response = self.client.get(
            "/api/screener/money-flow?period=day&direction=sideways"
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("direction must be 'in' or 'out'", response.json()["detail"])
        mock_call_flow.assert_not_called()
        mock_get_cache.assert_not_called()

    @patch("db.get_cached_data")
    @patch("flow_api._call_flow")
    def test_empty_direction_is_422(self, mock_call_flow, mock_get_cache):
        response = self.client.get("/api/screener/money-flow?period=day&direction=")

        self.assertEqual(response.status_code, 422)
        self.assertIn("direction must be 'in' or 'out'", response.json()["detail"])
        mock_call_flow.assert_not_called()
        mock_get_cache.assert_not_called()

    @patch("flow_api._call_flow")
    def test_invalid_limits_are_422(self, mock_call_flow):
        for limit in ("-1", "0", "101", "1000000", "abc", "1.5"):
            with self.subTest(limit=limit):
                response = self.client.get(
                    f"/api/screener/money-flow?period=day&direction=in&limit={limit}"
                )

                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"][0]["loc"][-1], "limit")
        mock_call_flow.assert_not_called()

    @patch("db.get_cached_data", return_value=[])
    def test_boundary_limits_are_accepted(self, mock_get_cache):
        for limit in (1, 100):
            with self.subTest(limit=limit):
                response = self.client.get(
                    f"/api/screener/money-flow?period=day&direction=in&limit={limit}"
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), [])


class TestFundamentalsDbScreenerValidation(unittest.TestCase):
    """Validate the stored-fundamentals screener's limits and thresholds."""

    def setUp(self):
        self.client = TestClient(flow_api.app)

    @patch("routers.database.db_timescale.get_conn")
    def test_invalid_limits_are_422(self, mock_get_conn):
        for limit in ("-1", "0", "501", "1000000", "abc", "1.5"):
            with self.subTest(limit=limit):
                response = self.client.get(f"/api/fundamentals-db?limit={limit}")

                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"][0]["loc"][-1], "limit")
        mock_get_conn.assert_not_called()

    @patch("routers.database.db_timescale.get_conn")
    def test_boundary_limits_are_accepted(self, mock_get_conn):
        mock_get_conn.return_value = _mock_db_connection()

        for limit in (1, 500):
            with self.subTest(limit=limit):
                response = self.client.get(f"/api/fundamentals-db?limit={limit}")

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"count": 0, "results": []})

    @patch("routers.database.db_timescale.get_conn")
    def test_non_numeric_thresholds_are_422(self, mock_get_conn):
        for name in (
            "min_market_cap",
            "max_pe",
            "min_dividend_yield",
            "min_roe",
            "max_debt_to_equity",
        ):
            with self.subTest(parameter=name):
                response = self.client.get(f"/api/fundamentals-db?{name}=lots")

                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"][0]["loc"][-1], name)
        mock_get_conn.assert_not_called()

    @patch("routers.database.db_timescale.get_conn")
    def test_empty_threshold_is_422(self, mock_get_conn):
        response = self.client.get("/api/fundamentals-db?min_market_cap=")

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"][0]["loc"][-1], "min_market_cap")
        mock_get_conn.assert_not_called()

    @patch("routers.database.db_timescale.get_conn")
    def test_non_finite_thresholds_are_422(self, mock_get_conn):
        for name in (
            "min_market_cap",
            "max_pe",
            "min_dividend_yield",
            "min_roe",
            "max_debt_to_equity",
        ):
            for value in ("nan", "inf", "-inf"):
                with self.subTest(parameter=name, value=value):
                    response = self.client.get(f"/api/fundamentals-db?{name}={value}")

                    self.assertEqual(response.status_code, 422)
                    self.assertEqual(response.json()["detail"][0]["loc"][-1], name)
        mock_get_conn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
