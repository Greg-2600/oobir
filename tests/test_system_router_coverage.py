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


def test_cache_flush_normalizes_symbol_and_endpoint(client):
    """Lowercase and whitespace-padded values reach the cache normalized."""
    with patch.object(system_routes.db, "clear_cache", return_value=2) as clear_cache:
        response = client.post(
            "/api/cache-flush",
            params={"endpoint": " Price-History ", "symbol": " aapl "},
        )

    assert response.status_code == 200
    assert response.json()["cleared"] == 2
    clear_cache.assert_called_once_with(
        endpoint="price-history", symbol="AAPL", strict=True
    )


@pytest.mark.parametrize("symbol", ["", "   "])
def test_cache_flush_rejects_blank_symbol(client, symbol):
    """A supplied blank symbol must not fall through to clearing everything."""
    with patch.object(system_routes.db, "clear_cache") as clear_cache:
        response = client.post("/api/cache-flush", params={"symbol": symbol})

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    clear_cache.assert_not_called()


@pytest.mark.parametrize("endpoint", ["", "   "])
def test_cache_flush_rejects_blank_endpoint(client, endpoint):
    """A supplied blank endpoint must not fall through to clearing everything."""
    with patch.object(system_routes.db, "clear_cache") as clear_cache:
        response = client.post("/api/cache-flush", params={"endpoint": endpoint})

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_ENDPOINT_DETAIL}
    clear_cache.assert_not_called()


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "BAD_SYMBOL"},
        {"symbol": "AA PL"},
        {"endpoint": "bad endpoint"},
        {"endpoint": "news/../price-history"},
        {"endpoint": "news_bad"},
        {"endpoint": "news;drop"},
    ],
)
def test_cache_flush_rejects_invalid_parameters(client, params):
    """Invalid symbols and endpoint names return 400 before touching the cache."""
    with patch.object(system_routes.db, "clear_cache") as clear_cache:
        response = client.post("/api/cache-flush", params=params)

    assert response.status_code == 400
    clear_cache.assert_not_called()
