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


def _mock_connection(rows: list[dict] | None = None):
    """Return (connection, cursor) mocks for read-only database routes."""
    conn = MagicMock()
    cursor = MagicMock()
    cursor.fetchall.return_value = rows or []
    conn.cursor.return_value.__enter__.return_value = cursor
    conn.cursor.return_value.__exit__.return_value = False
    return conn, cursor


@pytest.mark.parametrize(
    "path",
    [
        "/api/fundamentals-db",
        "/api/fundamentals-db/sectors",
        "/api/fundamentals-db/AAPL",
        "/api/db/stats",
    ],
)
def test_database_unavailable_returns_sanitized_503(client, path):
    """A database outage returns a stable 503 shape without connection details."""
    with patch.object(
        database_routes.db_timescale,
        "get_conn",
        side_effect=ConnectionError("connection refused at db.internal:5432"),
    ):
        response = client.get(path)

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "db.internal" not in response.text
    assert "5432" not in response.text


def test_list_sectors_empty_table_returns_empty_list(client):
    """An empty fundamentals table yields an empty sectors list."""
    conn, cursor = _mock_connection()
    with patch.object(database_routes.db_timescale, "get_conn", return_value=conn):
        response = client.get("/api/fundamentals-db/sectors")

    assert response.status_code == 200
    assert response.json() == {"sectors": []}
    cursor.execute.assert_called_once()
    conn.close.assert_called_once()


def test_get_fundamentals_db_empty_result_is_404(client):
    """No matching row in an empty fundamentals table returns 404."""
    conn, _cursor = _mock_connection()
    with (
        patch.object(database_routes.db_timescale, "get_conn", return_value=conn),
        patch.object(
            database_routes.db_timescale,
            "fetch_latest_fundamentals",
            return_value=None,
        ) as fetch,
    ):
        response = client.get("/api/fundamentals-db/aapl")

    assert response.status_code == 404
    assert response.json() == {"detail": "No fundamental data for AAPL"}
    fetch.assert_called_once_with(conn, "AAPL")
    conn.close.assert_called_once()


def test_get_db_stats_empty_tables_returns_zero_counts(client):
    """Empty tables report zero counts, null dates, and no stale tickers."""
    conn = MagicMock()
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        {
            "total_rows": 0,
            "tickers": 0,
            "most_recent_date": None,
            "oldest_date": None,
        },
        {"total_rows": 0, "tickers": 0, "last_fetched": None},
        {"total_rows": 0, "tickers": 0, "most_recent_date": None},
    ]
    cursor.fetchall.return_value = []
    conn.cursor.return_value.__enter__.return_value = cursor
    conn.cursor.return_value.__exit__.return_value = False

    with patch.object(database_routes.db_timescale, "get_conn", return_value=conn):
        response = client.get("/api/db/stats")

    assert response.status_code == 200
    assert response.json() == {
        "price_history": {
            "total_rows": 0,
            "tickers": 0,
            "most_recent_date": None,
            "oldest_date": None,
        },
        "fundamentals": {
            "total_rows": 0,
            "tickers": 0,
            "last_fetched": None,
        },
        "technical_indicators": {
            "total_rows": 0,
            "tickers": 0,
            "most_recent_date": None,
        },
        "stalest_tickers": [],
    }
    conn.close.assert_called_once()


@pytest.mark.parametrize(
    ("param", "value"),
    [
        ("limit", "0"),
        ("limit", "501"),
        ("limit", "-1"),
        ("limit", "abc"),
        ("limit", "1.5"),
        ("min_market_cap", "lots"),
        ("min_market_cap", "nan"),
        ("max_pe", "inf"),
        ("min_roe", "-inf"),
        ("min_dividend_yield", ""),
    ],
)
def test_invalid_fundamentals_query_params_rejected_before_db_access(
    client, param, value
):
    """Invalid query parameters return 422 without touching the database."""
    with patch.object(database_routes.db_timescale, "get_conn") as get_conn:
        response = client.get("/api/fundamentals-db", params={param: value})

    assert response.status_code == 422
    body = response.json()
    assert isinstance(body["detail"], list)
    assert body["detail"][0]["loc"][-1] == param
    assert {"loc", "msg", "type"} <= body["detail"][0].keys()
    get_conn.assert_not_called()


@pytest.mark.parametrize("limit", [1, 500])
def test_list_fundamentals_db_pagination_boundaries_accepted(client, limit):
    """The minimum and maximum allowed limit values are forwarded to SQL."""
    conn, cursor = _mock_connection([{"ticker": "AAPL", "market_cap": 1_000_000.0}])
    with patch.object(database_routes.db_timescale, "get_conn", return_value=conn):
        response = client.get("/api/fundamentals-db", params={"limit": limit})

    assert response.status_code == 200
    assert response.json() == {
        "count": 1,
        "results": [{"ticker": "AAPL", "market_cap": 1_000_000.0}],
    }
    query_params = cursor.execute.call_args.args[1]
    assert query_params[-1] == limit
    conn.close.assert_called_once()


def test_list_fundamentals_db_default_pagination_limit_is_100(client):
    """Omitting limit passes the documented default of 100 to the query."""
    conn, cursor = _mock_connection()
    with patch.object(database_routes.db_timescale, "get_conn", return_value=conn):
        response = client.get("/api/fundamentals-db")

    assert response.status_code == 200
    assert response.json() == {"count": 0, "results": []}
    query_params = cursor.execute.call_args.args[1]
    assert query_params[-1] == 100


def test_get_fundamentals_db_invalid_symbol_rejected_before_db_access(client):
    """A malformed ticker returns 400 without opening a database connection."""
    with patch.object(database_routes.db_timescale, "get_conn") as get_conn:
        response = client.get("/api/fundamentals-db/BAD_SYMBOL")

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    get_conn.assert_not_called()
