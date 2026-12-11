"""Build identity for deploy verification.

``GET /api/version`` reports the product version and the optional git commit.
The shared page footer requests that route on the page origin, which the web
proxy already forwards.
"""

import os
import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient as RawClient

import app_version
import flow_api

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
WEB = ROOT / "web"

VERSION_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\]", re.MULTILINE)


def _newest_released_version():
    versions = [
        match.group("version")
        for match in VERSION_HEADING.finditer(CHANGELOG.read_text(encoding="utf-8"))
        if match.group("version") != "Unreleased"
    ]
    assert versions
    return versions[0]


def test_app_version_matches_the_newest_changelog_release():
    assert app_version.APP_VERSION == _newest_released_version()
    assert flow_api.app.version == app_version.APP_VERSION


def test_missing_git_sha_is_unknown(monkeypatch):
    monkeypatch.delenv(app_version.GIT_SHA_ENV, raising=False)
    assert app_version.git_commit() == "unknown"
    assert app_version.version_payload() == {
        "version": app_version.APP_VERSION,
        "commit": "unknown",
    }


def test_git_sha_is_stripped_and_returned(monkeypatch):
    monkeypatch.setenv(app_version.GIT_SHA_ENV, "  abc1234  ")
    assert app_version.git_commit() == "abc1234"
    assert (
        app_version.git_commit({app_version.GIT_SHA_ENV: "v1.0.0-12-gabcdef0"})
        == "v1.0.0-12-gabcdef0"
    )


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "not a sha", "../etc/passwd", "a" * 65, "abc1234\nmore"],
)
def test_unsafe_git_sha_is_unknown(raw):
    assert app_version.git_commit({app_version.GIT_SHA_ENV: raw}) == "unknown"


def test_surrounding_whitespace_around_a_commit_is_stripped():
    assert app_version.git_commit({app_version.GIT_SHA_ENV: "abc1234\n"}) == "abc1234"


def test_explicit_environ_without_the_variable_is_unknown():
    assert app_version.git_commit({}) == "unknown"


def _iter_routes(routes):
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _iter_routes(original.routes)
        else:
            yield route


def test_version_route_is_on_the_system_router(monkeypatch):
    monkeypatch.setenv(app_version.GIT_SHA_ENV, "123da27")
    from fastapi.testclient import TestClient

    response = TestClient(flow_api.app).get("/api/version")
    assert response.status_code == 200
    assert response.json() == {
        "version": app_version.APP_VERSION,
        "commit": "123da27",
    }

    route = next(
        route
        for route in _iter_routes(flow_api.app.routes)
        if getattr(route, "path", None) == "/api/version"
    )
    assert route.endpoint.__module__ == "routers.system"


def test_version_route_requires_an_api_key(monkeypatch):
    """An empty key is anonymous. The test client would otherwise insert one."""
    monkeypatch.delenv(app_version.GIT_SHA_ENV, raising=False)
    response = RawClient(flow_api.app).get("/api/version", headers={"X-API-Key": ""})
    assert response.status_code == 401
    assert response.json()["detail"] == "Missing X-API-Key header"


def test_disabled_auth_allows_an_anonymous_version_read(monkeypatch):
    monkeypatch.setenv("OOBIR_AUTH_ENABLED", "false")
    response = RawClient(flow_api.app).get("/api/version", headers={"X-API-Key": ""})
    assert response.status_code == 200
    assert response.json()["version"] == app_version.APP_VERSION


def test_footer_requests_the_proxied_version_route():
    nav = (WEB / "nav.js").read_text(encoding="utf-8")
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert "/api/version" in nav
    assert "OOBIR_API_BASE" not in nav
    assert "cache: 'no-store'" in nav
    assert ".app-version" in css
    assert "color: #c9d1d9" in css
    assert "background: #161b22" in css

    pages = list(WEB.glob("*.html"))
    assert pages
    for page in pages:
        html = page.read_text(encoding="utf-8")
        assert 'src="nav.js"' in html, page.name


def test_version_env_is_read_from_the_process_environment(monkeypatch):
    """The helper reads the live environment when no mapping is passed."""
    monkeypatch.setenv(app_version.GIT_SHA_ENV, "deadbee")
    assert os.environ[app_version.GIT_SHA_ENV] == "deadbee"
    assert app_version.git_commit(None) == "deadbee"
