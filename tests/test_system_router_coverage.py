"""Offline coverage for the cache flush failures in the system router."""

from __future__ import annotations

import sqlite3
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import api_errors
import flow_api
from routers import system as system_routes


@pytest.fixture
def client():
    """Return a TestClient for the app that includes the system router."""
    return TestClient(flow_api.app)


def test_cache_flush_unexpected_error_is_generic_500(client):
    """Unexpected cache failures return a generic 500 without leaking details."""
    with patch.object(
        system_routes.db,
        "clear_cache",
        side_effect=RuntimeError("secret database path"),
    ):
        response = client.post("/api/cache-flush")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret database path" not in response.text


def test_cache_flush_dependency_error_is_503(client):
    """Unavailable cache dependencies are reported as a classified 503."""
    with patch.object(
        system_routes.db,
        "clear_cache",
        side_effect=sqlite3.OperationalError("database is locked"),
    ):
        response = client.post("/api/cache-flush", params={"endpoint": "news"})

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "database is locked" not in response.text


@pytest.mark.parametrize(
    "method,path",
    [("GET", "/api/cache-info"), ("POST", "/api/cache-flush")],
)
def test_cache_routes_surface_sqlite_outages_as_503(client, method, path):
    """Real cache-layer SQLite failures become a sanitized 503."""
    with patch.object(
        system_routes.db,
        "get_db_connection",
        side_effect=sqlite3.OperationalError("/secret/cache.db is locked"),
    ):
        response = client.request(method, path)

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "/secret" not in response.text


def test_cache_info_unexpected_error_is_generic_500(client):
    """Unexpected cache failures stay generic and do not leak exception text."""
    with patch.object(
        system_routes.db,
        "get_db_connection",
        side_effect=RuntimeError("secret database path"),
    ):
        response = client.get("/api/cache-info")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret database path" not in response.text
