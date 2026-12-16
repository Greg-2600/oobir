"""Offline contract tests: the Market Briefing endpoint table matches GET routes.

``tests/snapshots/flow_api_routes.json`` is the canonical registered-route
snapshot. These tests keep the README's "Endpoints Used by the Market Briefing"
table from drifting when a router gains a route or changes a method.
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
_MARKET_BRIEFING_TABLE_ROW = re.compile(r"^\|\s*(?P<target>[^|]*?)\s*\|")
_TABLE_SEPARATOR_CELL = re.compile(r"^:?-{3,}:?$")
_ROUTE_CODE_SPAN = re.compile(r"^`(?P<method>[A-Z]+)\s+(?P<path>[^`]+)`$")


def _market_briefing_section():
    start = README.index("### Endpoints Used by the Market Briefing\n")
    end = README.index("### Example API Calls\n")
    return README[start:end]


def _is_table_header_or_separator(line):
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    if not cells:
        return True
    if cells[0].lower() == "endpoint":
        return True
    return all(_TABLE_SEPARATOR_CELL.match(cell) for cell in cells)


def _documented_market_briefing_routes(section):
    """Parse ``| `METHOD /path` | ... |`` table rows from the Market Briefing section."""
    routes = []
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or _is_table_header_or_separator(stripped):
            continue
        match = _MARKET_BRIEFING_TABLE_ROW.match(stripped)
        if not match:
            raise ValueError(f"Malformed Market Briefing route row: {stripped!r}")
        code_span = match.group("target")
        inner_match = _ROUTE_CODE_SPAN.match(code_span)
        if not inner_match:
            raise ValueError(
                f"Malformed Market Briefing route code span: {code_span!r}"
            )
        method = inner_match.group("method")
        path = urlsplit(inner_match.group("path")).path
        if not path.startswith("/") or any(char.isspace() for char in path):
            raise ValueError(f"Market Briefing route path is invalid: {path!r}")
        routes.append((method, path))
    return routes


def _market_briefing_route_problems(section, routes):
    """Return a reason for each documented route that is not a snapshot GET route."""
    allowed_get_paths = {route["path"] for route in routes if "GET" in route["methods"]}
    problems = []
    seen = set()
    for method, path in _documented_market_briefing_routes(section):
        key = (method, path)
        if key in seen:
            problems.append(f"duplicate market briefing route: {method} {path}")
        seen.add(key)
        if method != "GET" or path not in allowed_get_paths:
            problems.append(
                f"market briefing route is not a GET route in snapshot: {method} {path}"
            )
    return problems


def test_market_briefing_table_routes_match_snapshot():
    section = _market_briefing_section()
    problems = _market_briefing_route_problems(section, ROUTES)
    assert problems == []


def test_market_briefing_table_parser_strips_query_strings_and_fragments():
    section = (
        "| Endpoint | Used for |\n"
        "| --- | --- |\n"
        "| `GET /api/batch/price-history?symbols=SPY,QQQ` | index |\n"
        "| `GET /api/fundamentals-db?limit=500#section` | bulk |\n"
    )
    assert _documented_market_briefing_routes(section) == [
        ("GET", "/api/batch/price-history"),
        ("GET", "/api/fundamentals-db"),
    ]


def test_market_briefing_route_check_reports_stale_method_and_duplicate_routes():
    routes = [{"path": "/api/fundamentals-db", "methods": ["GET"], "name": "db"}]
    section = (
        "| Endpoint | Used for |\n"
        "| --- | --- |\n"
        "| `GET /api/fundamentals-db` | valid |\n"
        "| `GET /api/renamed` | stale |\n"
        "| `POST /api/fundamentals-db` | wrong method |\n"
        "| `GET /api/fundamentals-db` | duplicate |\n"
    )

    problems = _market_briefing_route_problems(section, routes)

    assert problems == [
        "market briefing route is not a GET route in snapshot: GET /api/renamed",
        "market briefing route is not a GET route in snapshot: POST /api/fundamentals-db",
        "duplicate market briefing route: GET /api/fundamentals-db",
    ]


def test_market_briefing_route_check_rejects_non_get_routes_even_if_registered():
    routes = [{"path": "/api/example", "methods": ["POST"], "name": "example"}]
    section = (
        "| Endpoint | Used for |\n"
        "| --- | --- |\n"
        "| `POST /api/example` | write route |\n"
    )

    assert _market_briefing_route_problems(section, routes) == [
        "market briefing route is not a GET route in snapshot: POST /api/example"
    ]


@pytest.mark.parametrize(
    "line",
    [
        "| GET /api/fundamentals-db | missing backticks |",
        "| `get /api/fundamentals-db` | lowercase method |",
        "| `GET api/fundamentals-db` | missing leading slash |",
        "| `GET /api/fundamentals db` | path contains whitespace |",
    ],
)
def test_market_briefing_table_parser_rejects_malformed_rows(line):
    with pytest.raises(ValueError, match="Market Briefing"):
        _documented_market_briefing_routes(line + "\n")
