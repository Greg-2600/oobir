"""Offline tests for database router edge cases, invalid/missing parameters, empty results, and error responses."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import api_errors
import flow
import flow_api
from routers import database as database_routes


@pytest.fixture
def client():
    """Return a TestClient for the app."""
    return TestClient(flow_api.app)


def test_list_fundamentals_db_invalid_sort_col(client):
    """An invalid sort_by parameter falls back to market_cap cleanly."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = []
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    with patch.object(database_routes.db_timescale, "get_conn", return_value=mock_conn):
        response = client.get(
            "/api/fundamentals-db", params={"sort_by": "drop table fundamentals;"}
        )

    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 0
    assert data["results"] == []


def test_list_fundamentals_db_invalid_sort_dir(client):
    """An invalid sort_dir parameter defaults to desc cleanly."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = []
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    with patch.object(database_routes.db_timescale, "get_conn", return_value=mock_conn):
        response = client.get("/api/fundamentals-db", params={"sort_dir": "invalid"})

    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 0


def test_list_fundamentals_db_invalid_limit(client):
    """Out-of-range limit parameters return FastAPI validation error."""
    response = client.get("/api/fundamentals-db", params={"limit": 9999})
    assert response.status_code == 422


def test_list_fundamentals_db_unexpected_exception(client):
    """Unexpected database errors return 500 without leaking secrets."""
    with patch.object(
        database_routes.db_timescale,
        "get_conn",
        side_effect=RuntimeError("/secret/path/to/db.sqlite locked"),
    ):
        response = client.get("/api/fundamentals-db")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "/secret" not in response.text


def test_list_sectors_unexpected_exception(client):
    """Unexpected sector listing errors return 500 without leaking secrets."""
    with patch.object(
        database_routes.db_timescale,
        "get_conn",
        side_effect=RuntimeError("/secret/path sectors error"),
    ):
        response = client.get("/api/fundamentals-db/sectors")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "/secret" not in response.text


def test_get_fundamentals_db_not_found(client):
    """A missing ticker in fundamentals db returns 404."""
    mock_conn = MagicMock()
    with (
        patch.object(database_routes.db_timescale, "get_conn", return_value=mock_conn),
        patch.object(
            database_routes.db_timescale, "fetch_latest_fundamentals", return_value=None
        ),
    ):
        response = client.get("/api/fundamentals-db/ZZZZ")

    assert response.status_code == 404
    assert "ZZZZ" in response.json()["detail"]


def test_get_fundamentals_db_market_data_error_propagates(client):
    """MarketDataError from fetch_latest_fundamentals returns 503 per app exception handler."""
    mock_conn = MagicMock()
    with (
        patch.object(database_routes.db_timescale, "get_conn", return_value=mock_conn),
        patch.object(
            database_routes.db_timescale,
            "fetch_latest_fundamentals",
            side_effect=flow.MarketDataError("upstream error"),
        ),
    ):
        response = client.get("/api/fundamentals-db/AAPL")

    assert response.status_code == 503


def test_get_fundamentals_db_unexpected_exception(client):
    """Unexpected errors fetching ticker fundamentals return 500 sanitized."""
    mock_conn = MagicMock()
    with (
        patch.object(database_routes.db_timescale, "get_conn", return_value=mock_conn),
        patch.object(
            database_routes.db_timescale,
            "fetch_latest_fundamentals",
            side_effect=RuntimeError("secret connection failure"),
        ),
    ):
        response = client.get("/api/fundamentals-db/AAPL")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret connection failure" not in response.text


def test_get_db_stats_unexpected_exception(client):
    """Unexpected database stats errors return 500 sanitized."""
    with patch.object(
        database_routes.db_timescale,
        "get_conn",
        side_effect=RuntimeError("secret stats database error"),
    ):
        response = client.get("/api/db/stats")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret stats database error" not in response.text
