"""Offline contract tests: the ML Predictions API docs match GET routes.

``tests/snapshots/flow_api_routes.json`` is the canonical registered-route
snapshot. These tests keep the ``Method``/``Path`` table in
``docs/ML_PREDICTIONS.md`` from drifting when a router gains a route or
changes a method.
"""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
ML_PREDICTIONS_DOC = (ROOT / "docs" / "ML_PREDICTIONS.md").read_text(encoding="utf-8")
ROUTES = json.loads(
    (ROOT / "tests" / "snapshots" / "flow_api_routes.json").read_text(encoding="utf-8")
)
_TABLE_SEPARATOR_CELL = re.compile(r"^:?-{3,}:?$")
_METHOD_CODE_SPAN = re.compile(r"^`(?P<method>[A-Z]+)`$")
_PATH_CODE_SPAN = re.compile(r"^`(?P<path>[^`]+)`$")


def _ml_predictions_section():
    start = ML_PREDICTIONS_DOC.index("## 7. API reference\n")
    end = ML_PREDICTIONS_DOC.index("### Example: explore request\n")
    return ML_PREDICTIONS_DOC[start:end]


def _table_cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _documented_ml_routes(section):
    """Parse ``| `METHOD` | `/path` | ... |`` rows from the API table."""
    routes = []
    table_started = False
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            if table_started:
                break
            continue
        cells = _table_cells(stripped)
        if not table_started:
            if (
                len(cells) >= 2
                and cells[0].lower() == "method"
                and cells[1].lower() == "path"
            ):
                table_started = True
            continue
        if all(_TABLE_SEPARATOR_CELL.match(cell) for cell in cells):
            continue
        if len(cells) < 2:
            raise ValueError(f"Malformed ML_PREDICTIONS route row: {stripped!r}")
        method_match = _METHOD_CODE_SPAN.match(cells[0])
        path_match = _PATH_CODE_SPAN.match(cells[1])
        if not method_match or not path_match:
            raise ValueError(f"Malformed ML_PREDICTIONS route row: {stripped!r}")
        method = method_match.group("method")
        raw_path = path_match.group("path")
        parsed = urlsplit(raw_path)
        path = parsed.path
        if (
            parsed.scheme
            or parsed.netloc
            or not path.startswith("/")
            or any(char.isspace() for char in path)
        ):
            raise ValueError(f"ML_PREDICTIONS route path is invalid: {raw_path!r}")
        routes.append((method, path))
    return routes


def _ml_route_problems(section, routes):
    """Return a reason for each documented route that is not a snapshot GET route."""
    allowed_get_paths = {route["path"] for route in routes if "GET" in route["methods"]}
    problems = []
    seen = set()
    for method, path in _documented_ml_routes(section):
        key = (method, path)
        if key in seen:
            problems.append(f"duplicate ML_PREDICTIONS route: {method} {path}")
        seen.add(key)
        if method != "GET" or path not in allowed_get_paths:
            problems.append(
                f"ML_PREDICTIONS route is not a GET route in snapshot: {method} {path}"
            )
    return problems


def test_ml_predictions_api_routes_match_snapshot():
    section = _ml_predictions_section()
    routes = _documented_ml_routes(section)
    assert ("GET", "/api/ml/options") in routes
    assert ("GET", "/api/predict/{symbol}/explore") in routes
    assert _ml_route_problems(section, ROUTES) == []


def test_ml_predictions_table_parser_strips_query_strings_and_fragments():
    section = (
        "| Method | Path | Purpose |\n"
        "| --- | --- | --- |\n"
        "| `GET` | `/api/ml/options?verbose=true` | options |\n"
        "| `GET` | `/api/predict/{symbol}/features?top_n=5#drivers` | drivers |\n"
    )
    assert _documented_ml_routes(section) == [
        ("GET", "/api/ml/options"),
        ("GET", "/api/predict/{symbol}/features"),
    ]


def test_ml_predictions_route_check_reports_stale_method_and_duplicate_routes():
    routes = [{"path": "/api/ml/options", "methods": ["GET"], "name": "ml_options"}]
    section = (
        "| Method | Path | Purpose |\n"
        "| --- | --- | --- |\n"
        "| `GET` | `/api/ml/options` | valid |\n"
        "| `GET` | `/api/ml/renamed` | stale |\n"
        "| `POST` | `/api/ml/options` | wrong method |\n"
        "| `GET` | `/api/ml/options` | duplicate |\n"
    )

    assert _ml_route_problems(section, routes) == [
        "ML_PREDICTIONS route is not a GET route in snapshot: GET /api/ml/renamed",
        "ML_PREDICTIONS route is not a GET route in snapshot: POST /api/ml/options",
        "duplicate ML_PREDICTIONS route: GET /api/ml/options",
    ]


def test_ml_predictions_route_check_rejects_non_get_routes_even_if_registered():
    routes = [{"path": "/api/example", "methods": ["POST"], "name": "example"}]
    section = (
        "| Method | Path | Purpose |\n"
        "| --- | --- | --- |\n"
        "| `POST` | `/api/example` | write route |\n"
    )

    assert _ml_route_problems(section, routes) == [
        "ML_PREDICTIONS route is not a GET route in snapshot: POST /api/example"
    ]


@pytest.mark.parametrize(
    "line",
    [
        "| GET | `/api/ml/options` | missing method backticks |",
        "| `GET` | /api/ml/options | missing path backticks |",
        "| `get` | `/api/ml/options` | lowercase method |",
        "| `GET` | `api/ml/options` | missing leading slash |",
        "| `GET` | `/api/ml options` | path contains whitespace |",
        "| `GET` | | empty path |",
        "| `GET` |",
    ],
)
def test_ml_predictions_table_parser_rejects_malformed_rows(line):
    section = "| Method | Path | Purpose |\n| --- | --- | --- |\n" + line + "\n"
    with pytest.raises(ValueError, match="ML_PREDICTIONS"):
        _documented_ml_routes(section)
