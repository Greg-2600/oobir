"""Offline contract tests for the documented decision-engine endpoint."""

import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import flow
import flow_api

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLOW_API = (ROOT / "flow_api.py").read_text(encoding="utf-8")
STRATEGY_ROUTER = (ROOT / "routers" / "strategy.py").read_text(encoding="utf-8")


def _readme_api_endpoints():
    start = README.index("### API Endpoints\n")
    end = README.index("### Example API Calls\n")
    return README[start:end]


class TestDecisionEngineDocs(unittest.TestCase):
    """Keep the README contract for /api/decision-engine aligned with the app."""

    def test_route_is_registered_and_documented(self):
        self.assertIn('@router.get("/api/decision-engine/{symbol}")', STRATEGY_ROUTER)
        self.assertIn("strategy_router", FLOW_API)
        self.assertIn("`GET /api/decision-engine/{symbol}`", _readme_api_endpoints())

    def test_documented_portfolio_parameter_matches_the_parser(self):
        docs = _readme_api_endpoints()
        self.assertIn("`portfolio`", docs)
        self.assertIn("comma-separated", docs)
        self.assertIn("at most 12 tickers", docs)

        match = re.search(
            r"def _parse_portfolio_tickers\(.*?return unique\[:12\]",
            FLOW_API,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        parser = match.group(0)
        self.assertIn("if value == symbol", parser)
        self.assertIn("if value in unique", parser)

    @patch("flow_api.get_price_history_payload")
    @patch("flow_api.get_fundamentals_payload")
    def test_documented_response_fields_match_the_payload(
        self, mock_fundamentals, mock_price_history
    ):
        mock_fundamentals.return_value = {"sector": "Technology", "trailingPE": 20.0}
        mock_price_history.return_value = {
            "data": [{"Close": 100.0 + index} for index in range(60)]
        }

        payload = flow_api.get_decision_engine_payload("AAPL")
        docs = _readme_api_endpoints()
        for key in (
            "action",
            "action_label",
            "score",
            "base_score",
            "confidence",
            "risk_gates",
            "reason_codes",
            "metrics",
            "component_scores",
            "portfolio_adjustments",
        ):
            with self.subTest(key=key):
                self.assertIn(key, payload)
                self.assertIn(f"`{key}`", docs)

    def test_documented_error_semantics_match_the_route(self):
        client = TestClient(flow_api.app)
        with patch(
            "flow_api.get_decision_engine_payload",
            side_effect=flow.MarketDataError("provider down"),
        ):
            response = client.get("/api/decision-engine/AAPL")
        self.assertEqual(response.status_code, 503)
        self.assertIn("503", _readme_api_endpoints())

        with patch(
            "flow_api.get_decision_engine_payload",
            side_effect=RuntimeError("secret internal detail"),
        ):
            response = client.get("/api/decision-engine/AAPL")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["detail"], "Internal server error")
        self.assertNotIn("secret internal detail", response.text)
        self.assertIn("generic 500", _readme_api_endpoints())


if __name__ == "__main__":
    unittest.main()
