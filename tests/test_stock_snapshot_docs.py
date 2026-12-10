"""Offline contract tests for the documented stock-snapshot endpoint."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLOW_API = (ROOT / "flow_api.py").read_text(encoding="utf-8")
MARKET_DATA_ROUTER = (ROOT / "routers" / "market_data.py").read_text(encoding="utf-8")


def _readme_api_endpoints():
    start = README.index("### API Endpoints\n")
    end = README.index("### Example API Calls\n")
    return README[start:end]


def _snapshot_signature():
    match = re.search(
        r"def get_stock_snapshot\((.*?)\):", MARKET_DATA_ROUTER, re.DOTALL
    )
    assert match is not None
    return match.group(1)


def _snapshot_payload():
    match = re.search(
        r"snapshot: dict\[str, Any\] = \{(.*?)\n    \}",
        MARKET_DATA_ROUTER,
        re.DOTALL,
    )
    assert match is not None
    return match.group(1)


class TestStockSnapshotDocs(unittest.TestCase):
    """Keep the README contract for /api/stock-snapshot aligned with the app."""

    def test_route_is_registered_and_documented(self):
        self.assertIn('@router.get("/api/stock-snapshot/{symbol}")', MARKET_DATA_ROUTER)
        self.assertIn("market_data_router", FLOW_API)
        self.assertIn("`GET /api/stock-snapshot/{symbol}`", _readme_api_endpoints())

    def test_documented_query_parameters_match_the_endpoint(self):
        signature = _snapshot_signature()
        docs = _readme_api_endpoints()
        for name in ("related_limit", "exclude", "portfolio"):
            with self.subTest(name=name):
                self.assertIn(name, signature)
                self.assertIn(f"`{name}`", docs)
        self.assertIn("Query(default=3, ge=1, le=10)", signature)
        self.assertIn("default `3`", docs)
        self.assertIn("`1-10`", docs)
        self.assertIn("at most 12 tickers", docs)

    def test_documented_sections_match_the_snapshot_payload(self):
        keys = re.findall(r'"([a-z_]+)":', _snapshot_payload())
        docs = _readme_api_endpoints()
        self.assertTrue(keys)
        for key in keys:
            with self.subTest(key=key):
                self.assertIn(f"`{key}`", docs)

    def test_documented_status_codes_match_error_handling(self):
        docs = _readme_api_endpoints()
        self.assertIn("@app.exception_handler(flow.MarketDataError)", FLOW_API)
        self.assertIn("status_code=503", FLOW_API)
        self.assertIn('"Retry-After"', FLOW_API)
        self.assertIn("503", docs)
        self.assertIn("422", docs)
        self.assertIn("section_errors", _snapshot_payload())
        self.assertIn("`section_errors`", docs)


if __name__ == "__main__":
    unittest.main()
