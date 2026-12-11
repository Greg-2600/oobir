"""Pin browser API calls to routes the API registers for GET.

The web proxy forwards only GET and HEAD requests, so a browser call to a
registered POST route is unreachable in production. These tests scan the
static UI assets for ``/api/`` literals and check each one against the live
route table, matching dynamic route segments such as ``{symbol}``.
"""

import re
from pathlib import Path

import flow_api

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
API_LITERAL = re.compile(r"/api/[A-Za-z0-9_./{}\-]*")


def _iter_registered_routes(routes):
    for route in routes:
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            yield from _iter_registered_routes(original_router.routes)
        else:
            yield route


def _registered_get_paths():
    paths = set()
    for route in _iter_registered_routes(flow_api.app.routes):
        path = getattr(route, "path", "")
        if path.startswith("/api/") and "GET" in (
            getattr(route, "methods", None) or []
        ):
            paths.add(path)
    return paths


def _route_pattern(route_path):
    parts = re.split(r"(\{[^/]+\})", route_path)
    return re.compile(
        "^"
        + "".join(
            "[^/]+" if part.startswith("{") and part.endswith("}") else re.escape(part)
            for part in parts
        )
        + "$"
    )


def _route_serves_literal(route_path, literal):
    if literal.endswith("/"):
        # A literal ending in a slash is the start of a path assembled in JS.
        return route_path.startswith(literal) or _route_pattern(route_path).match(
            literal + "placeholder"
        )
    return _route_pattern(route_path).match(literal) is not None


def _browser_api_literals():
    literals = set()
    for path in sorted(WEB_DIR.glob("*")):
        if path.suffix not in (".html", ".js"):
            continue
        for literal in API_LITERAL.findall(path.read_text(encoding="utf-8")):
            if literal == "/api/" or "..." in literal:
                continue
            literals.add((path.name, literal))
    return literals


def test_browser_api_literals_match_registered_get_routes():
    """Every API path used by the UI must be servable by the GET-only proxy."""
    registered = _registered_get_paths()
    unmatched = [
        (asset, literal)
        for asset, literal in _browser_api_literals()
        if not any(_route_serves_literal(route, literal) for route in registered)
    ]
    assert unmatched == []


def test_retired_browser_routes_are_not_referenced():
    """Unregistered routes replaced by the screen route must stay out of the UI."""
    retired = ("/api/featured-tickers", "/api/screen-undervalued-growth")
    for path in sorted(WEB_DIR.glob("*")):
        if path.suffix not in (".html", ".js"):
            continue
        text = path.read_text(encoding="utf-8")
        for route in retired:
            assert route not in text, f"{path.name} still calls {route}"
