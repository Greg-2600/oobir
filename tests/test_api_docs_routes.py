"""Offline contract tests: the README endpoint list matches the route table.

``tests/snapshots/flow_api_routes.json`` is the canonical registered-route
snapshot. These tests keep the README's "API Endpoints" section from drifting
when a router gains a route or changes a method.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
ROUTES = json.loads(
    (ROOT / "tests" / "snapshots" / "flow_api_routes.json").read_text(encoding="utf-8")
)


def _api_endpoints_section():
    start = README.index("### API Endpoints\n")
    end = README.index("### Example API Calls\n")
    return README[start:end]


def test_every_registered_api_route_is_documented():
    section = _api_endpoints_section()
    missing = sorted(
        {
            route["path"]
            for route in ROUTES
            if route["path"].startswith("/api/") and route["path"] not in section
        }
    )
    assert not missing, f"Undocumented /api routes: {missing}"


def test_documented_methods_match_registered_methods():
    section = _api_endpoints_section()
    missing = []
    for route in ROUTES:
        if not route["path"].startswith("/api/"):
            continue
        for method in route["methods"]:
            pattern = rf"`{method}\s+{re.escape(route['path'])}"
            if not re.search(pattern, section):
                missing.append(f"{method} {route['path']}")
    assert not missing, f"Routes listed with the wrong method: {sorted(missing)}"
