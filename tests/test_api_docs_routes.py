"""Offline contract tests: the README endpoint list matches the route table.

``tests/snapshots/flow_api_routes.json`` is the canonical registered-route
snapshot. These tests keep the README's "API Endpoints" section from drifting
when a router gains a route or changes a method.
"""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
ROUTES = json.loads(
    (ROOT / "tests" / "snapshots" / "flow_api_routes.json").read_text(encoding="utf-8")
)
_ROUTE_BULLET = re.compile(r"^- `(?P<method>[A-Z]+)\s+(?P<target>[^`]+)`")


def _api_endpoints_section():
    start = README.index("### API Endpoints\n")
    end = README.index("### Example API Calls\n")
    return README[start:end]


def _documented_route_bullets(section):
    """Parse ``- `METHOD /path` `` bullets from the README endpoint section."""
    bullets = []
    for line in section.splitlines():
        if not line.startswith("- "):
            continue
        match = _ROUTE_BULLET.match(line)
        if not match:
            raise ValueError(f"Malformed API route bullet: {line!r}")
        method = match.group("method")
        path = urlsplit(match.group("target")).path
        if not path.startswith("/"):
            raise ValueError(f"API route bullet does not start with '/': {line!r}")
        bullets.append((method, path))
    return bullets


def _route_bullet_problems(section, routes):
    """Return a reason for each README route bullet missing from the snapshot."""
    allowed = {
        (method, route["path"]) for route in routes for method in route["methods"]
    }
    problems = []
    seen = set()
    for method, path in _documented_route_bullets(section):
        key = (method, path)
        if key in seen:
            problems.append(f"duplicate documented route: {method} {path}")
        seen.add(key)
        if key not in allowed:
            problems.append(f"documented route not in snapshot: {method} {path}")
    return problems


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


def test_every_documented_route_bullet_matches_the_route_snapshot():
    problems = _route_bullet_problems(_api_endpoints_section(), ROUTES)
    assert problems == []


def test_route_bullet_parser_strips_query_strings_and_fragments():
    section = (
        "- `GET /api/predict/{symbol}?horizon=5` - forecast\n"
        "- `POST /api/example#section` - example\n"
    )
    assert _documented_route_bullets(section) == [
        ("GET", "/api/predict/{symbol}"),
        ("POST", "/api/example"),
    ]


def test_route_bullet_check_reports_stale_wrong_method_and_duplicate_routes():
    routes = [{"path": "/api/health", "methods": ["GET"], "name": "health"}]
    section = (
        "- `GET /api/health` - health\n"
        "- `GET /api/renamed` - stale route\n"
        "- `POST /api/health` - wrong method\n"
        "- `GET /api/health` - duplicate\n"
    )

    problems = _route_bullet_problems(section, routes)

    assert problems == [
        "documented route not in snapshot: GET /api/renamed",
        "documented route not in snapshot: POST /api/health",
        "duplicate documented route: GET /api/health",
    ]


@pytest.mark.parametrize(
    "line",
    [
        "- GET /api/health - missing backticks",
        "- `get /api/health` - lowercase method",
        "- `GET api/health` - missing leading slash",
    ],
)
def test_route_bullet_parser_rejects_malformed_bullets(line):
    with pytest.raises(ValueError, match="API route bullet"):
        _documented_route_bullets(line + "\n")
