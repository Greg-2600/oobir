"""Offline static-asset contract for every page in ``web/``.

Every local ``src`` and ``href`` attribute in ``web/*.html`` must point to
an existing file under ``web/`` or to a registered GET route. External URLs,
protocol-relative URLs, non-HTTP schemes, and in-page fragments are ignored.
Script and style bodies are parsed as data, so only real HTML attributes are
checked.
"""

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

import flow_api

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


class _ReferenceParser(HTMLParser):
    """Collect ``src`` and ``href`` attributes from a static HTML page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.references = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name.lower() in {"src", "href"} and value is not None:
                self.references.append((tag.lower(), name.lower(), value))


def _references(html):
    parser = _ReferenceParser()
    parser.feed(html)
    parser.close()
    return parser.references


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
        methods = getattr(route, "methods", None) or []
        if path and "GET" in methods:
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


def _matches_route(path, routes):
    for route in routes:
        if route == path:
            return True
        if "{" in route and _route_pattern(route).match(path):
            return True
    return False


def _is_ignored_reference(value):
    if value.startswith(("#", "//")):
        return True
    return bool(_SCHEME.match(value))


def _local_file(path, web_dir):
    """Return the resolved file for a local URL path, or ``None``."""
    if not path:
        return None
    root = web_dir.resolve()
    candidate = (root / unquote(path).lstrip("/")).resolve()
    if candidate != root and root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def _reference_problem(value, web_dir, routes):
    """Return why a reference is broken, or ``None`` when it is valid."""
    stripped = value.strip()
    if _is_ignored_reference(stripped):
        return None
    path = urlsplit(stripped).path
    if not path:
        return "empty local reference"
    if _local_file(path, web_dir) is not None:
        return None
    route_path = path if path.startswith("/") else "/" + path
    if _matches_route(route_path, routes):
        return None
    return f"{stripped!r} is not a file under web/ or a registered GET route"


def _broken_references(pages, web_dir, routes):
    problems = []
    for page in pages:
        html = page.read_text(encoding="utf-8")
        for tag, attr, value in _references(html):
            reason = _reference_problem(value, web_dir, routes)
            if reason:
                problems.append(f"{page.name}: <{tag} {attr}={value!r}>: {reason}")
    return problems


def test_every_local_web_reference_resolves_to_file_or_route():
    """Renamed scripts, styles, pages, or routes must fail this offline check."""
    pages = sorted(WEB_DIR.glob("*.html"))
    assert pages
    assert _broken_references(pages, WEB_DIR, _registered_get_paths()) == []


def test_reference_parser_ignores_markup_inside_script_bodies():
    html = (
        "<script>el.innerHTML = '<a href=\"missing.html\">x</a>';</script>"
        '<a href="index.html">Home</a>'
    )
    assert _references(html) == [("a", "href", "index.html")]


def test_static_asset_check_accepts_files_routes_and_external_urls(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "styles.css").write_text("", encoding="utf-8")
    routes = {"/", "/api/health", "/api/fundamentals/{symbol}"}

    valid = [
        "styles.css",
        "styles.css?v=4",
        "styles.css#top",
        "/styles.css",
        "#main-content",
        "https://cdn.example.com/lib.js",
        "//cdn.example.com/lib.js",
        "mailto:ops@example.com",
        "data:text/css,body{}",
        "/",
        "/api/health",
        "/api/fundamentals/AAPL",
        "api/health",
    ]
    for value in valid:
        assert _reference_problem(value, web, routes) is None, value


@pytest.mark.parametrize(
    "value",
    ["missing.js", "assets/logo.svg", "../secret.txt", "/api/unknown", ""],
)
def test_static_asset_check_rejects_broken_local_references(tmp_path, value):
    web = tmp_path / "web"
    web.mkdir()
    (tmp_path / "secret.txt").write_text("", encoding="utf-8")
    routes = {"/api/health"}

    problem = _reference_problem(value, web, routes)
    assert problem is not None, value


def test_broken_references_reports_page_and_attribute(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "app.js").write_text("", encoding="utf-8")
    page = web / "page.html"
    page.write_text(
        '<link rel="stylesheet" href="styles.css"><script src="app.js?v=2"></script>',
        encoding="utf-8",
    )

    problems = _broken_references([page], web, {"/api/health"})
    assert len(problems) == 1
    assert "page.html" in problems[0]
    assert "styles.css" in problems[0]
