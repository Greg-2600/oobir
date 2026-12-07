"""Offline contract tests for the documented related-stocks endpoint."""

import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import flow_api

README = (ROOT / "README.md").read_text(encoding="utf-8")
FLOW_API = (ROOT / "flow_api.py").read_text(encoding="utf-8")
MARKET_DATA_ROUTER = (ROOT / "routers" / "market_data.py").read_text(encoding="utf-8")


def _readme_api_endpoints():
    start = README.index("### API Endpoints\n")
    end = README.index("### Example API Calls\n")
    return README[start:end]


def _related_stocks_signature():
    match = re.search(
        r"def get_related_stocks\((.*?)\):", MARKET_DATA_ROUTER, re.DOTALL
    )
    assert match is not None
    return match.group(1)


def _related_stocks_payload():
    match = re.search(
        r"def get_related_stocks_payload\((.*?)\n    finally:\n        conn.close\(\)",
        FLOW_API,
        re.DOTALL,
    )
    assert match is not None
    return match.group(0)


class TestRelatedStocksDocs(unittest.TestCase):
    """Keep the README contract for /api/related-stocks aligned with the app."""

    def test_route_is_registered_and_documented(self):
        self.assertIn('@router.get("/api/related-stocks/{symbol}")', MARKET_DATA_ROUTER)
        self.assertIn("market_data_router", FLOW_API)
        self.assertIn(
            "`GET /api/related-stocks/{symbol}`",
            _readme_api_endpoints(),
        )

    def test_documented_query_parameters_match_the_endpoint(self):
        signature = _related_stocks_signature()
        docs = _readme_api_endpoints()
        for name in ("limit", "exclude"):
            with self.subTest(name=name):
                self.assertIn(name, signature)
                self.assertIn(f"`{name}`", docs)
        self.assertIn("Query(default=3, ge=1, le=10)", signature)
        self.assertIn("default `3`", docs)
        self.assertIn("`1-10`", docs)
        self.assertIn("comma-separated", docs)
        self.assertIn("case-insensitively", docs)

        client = TestClient(flow_api.app)
        for limit in ("0", "11"):
            with self.subTest(limit=limit):
                response = client.get(f"/api/related-stocks/AAPL?limit={limit}")
                self.assertEqual(response.status_code, 422)

    def test_documented_payload_fields_match_the_payload(self):
        with (
            patch("db_timescale.get_conn"),
            patch(
                "db_timescale.fetch_related_fundamentals",
                return_value=[
                    {
                        "ticker": "AAPL",
                        "raw_info": {
                            "symbol": "AAPL",
                            "currentPrice": 100.0,
                            "previousClose": 99.0,
                            "volume": 1000,
                        },
                    },
                    {
                        "ticker": "OK",
                        "raw_info": {
                            "symbol": "OK",
                            "shortName": "OK Corp",
                            "currentPrice": 101.0,
                            "previousClose": 100.0,
                            "volume": 2000,
                        },
                    },
                ],
            ),
        ):
            payload = flow_api.get_related_stocks_payload("AAPL", 3, "")

        docs = _readme_api_endpoints()
        self.assertIn("symbol", payload)
        self.assertIn("related", payload)
        self.assertTrue(payload["related"])
        for key in payload["related"][0]:
            with self.subTest(key=key):
                self.assertIn(f"`{key}`", docs)

    def test_documented_error_semantics_match_the_route(self):
        client = TestClient(flow_api.app)
        docs = _readme_api_endpoints()
        self.assertIn("503", docs)
        self.assertIn("generic 500", docs)

        with patch(
            "flow_api.get_related_stocks_payload",
            side_effect=flow_api.flow.MarketDataError("provider down"),
        ):
            response = client.get("/api/related-stocks/AAPL")
        self.assertEqual(response.status_code, 503)

        with patch(
            "flow_api.get_related_stocks_payload",
            side_effect=RuntimeError("secret internal detail"),
        ):
            response = client.get("/api/related-stocks/AAPL")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["detail"], "Internal server error")
        self.assertNotIn("secret internal detail", response.text)

    def test_excluded_symbols_are_normalized_and_never_returned(self):
        payload_source = _related_stocks_payload()
        self.assertIn(".strip().upper()", payload_source)
        self.assertIn("excluded.add(symbol)", payload_source)
        self.assertIn("if cand in excluded", payload_source)


if __name__ == "__main__":
    unittest.main()
