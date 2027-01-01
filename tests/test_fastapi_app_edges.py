"""Offline edge tests for the FastAPI app assembled by fastapi_app.build_fastapi.

These tests drive the real ``flow_api.app`` through the FastAPI TestClient with
every data source mocked: health and core route response shapes, invalid
tickers and query parameters rejected before any provider call, upstream
failures mapped to clean JSON errors, and middleware response shape
(correlation IDs and gzip compression). No network access is required.
"""

from __future__ import annotations

import uuid
from unittest.mock import patch

import psycopg2
import pytest
from fastapi.testclient import TestClient

import api_errors
import app_version
import flow
import flow_api


@pytest.fixture
def client():
    """Return a TestClient for the assembled app (conftest injects the API key)."""
    return TestClient(flow_api.app)


@pytest.fixture
def ai_disabled(monkeypatch):
    """Keep AI health fields deterministic with the AI opt-in flag off."""
    monkeypatch.delenv("OOBIR_AI_ENABLED", raising=False)
    monkeypatch.delenv("OOBIR_LLM_BACKEND", raising=False)


# ---------------------------------------------------------------------------
# Health and core route response shapes
# ---------------------------------------------------------------------------


def test_health_route_reports_full_shape_when_ai_is_disabled(client, ai_disabled):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "status",
        "service",
        "ollama_configured",
        "ai_enabled",
        "ai_backend",
        "ollama_status",
    }
    assert body["status"] == "healthy"
    assert body["service"] == "oobir-api"
    assert body["ollama_configured"] == flow_api.OLLAMA_HOST
    assert body["ai_enabled"] is False
    assert body["ai_backend"] == "none"
    assert body["ollama_status"] == "disabled"


def test_api_health_route_reports_full_shape(client, ai_disabled):
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "status",
        "service",
        "ai_enabled",
        "ai_backend",
        "ollama_status",
    }
    assert body["status"] == "ok"
    assert body["service"] == "OOBIR Stock Analysis API"
    assert body["ai_enabled"] is False
    assert body["ai_backend"] == "none"
    assert body["ollama_status"] == "disabled"


def test_root_route_advertises_docs_and_ollama_host(client, ai_disabled):
    response = client.get("/")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"message", "docs", "redoc", "ollama_host"}
    assert body["message"] == "OOBIR Stock Analysis API"
    assert body["docs"] == "/docs"
    assert body["redoc"] == "/redoc"
    assert body["ollama_host"] == flow_api.OLLAMA_HOST


def test_openapi_documentation_matches_the_app_identity(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "OOBIR Stock Analysis API"
    assert schema["info"]["version"] == app_version.APP_VERSION
    assert "/health" in schema["paths"]
    assert "/api/fundamentals/{symbol}" in schema["paths"]


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
def test_docs_pages_serve_html(client, path):
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")


# ---------------------------------------------------------------------------
# Invalid tickers and query parameters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/news/BAD_SYMBOL",
        "/api/calendar/BAD_SYMBOL",
        "/api/option-chain/BAD_SYMBOL",
        "/api/related-stocks/BAD_SYMBOL",
        "/api/stock-snapshot/BAD_SYMBOL",
    ],
)
def test_invalid_symbol_is_400_without_touching_data_sources(client, path):
    with (
        patch("db.get_cached_data") as cached,
        patch("flow.get_news") as news,
        patch("flow.get_calendar") as calendar,
        patch("flow.get_option_chain") as option_chain,
        patch("flow_api.get_related_stocks_payload") as related,
        patch("flow_api.get_fundamentals_payload") as fundamentals,
        patch("flow_api.get_price_history_payload") as price_history,
        patch("flow_api.get_decision_engine_payload") as decision,
    ):
        response = client.get(path)

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    for mock in (
        cached,
        news,
        calendar,
        option_chain,
        related,
        fundamentals,
        price_history,
        decision,
    ):
        mock.assert_not_called()


@pytest.mark.parametrize("value", ["0", "11", "abc"])
def test_related_stocks_limit_bounds_are_422_before_work(client, value):
    with patch("flow_api.get_related_stocks_payload") as related:
        response = client.get("/api/related-stocks/AAPL", params={"limit": value})

    assert response.status_code == 422
    related.assert_not_called()


def test_stock_snapshot_related_limit_bound_is_422_before_work(client):
    with patch("flow_api.get_fundamentals_payload") as fundamentals:
        response = client.get("/api/stock-snapshot/AAPL", params={"related_limit": 0})

    assert response.status_code == 422
    fundamentals.assert_not_called()


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 501},
        {"min_market_cap": "nan"},
        {"max_pe": "inf"},
    ],
)
def test_fundamentals_db_query_validation_is_422_before_db_access(client, params):
    with patch("db_timescale.get_conn") as get_conn:
        response = client.get("/api/fundamentals-db", params=params)

    assert response.status_code == 422
    get_conn.assert_not_called()


# ---------------------------------------------------------------------------
# Upstream failures return clean errors
# ---------------------------------------------------------------------------


def test_market_data_error_on_data_route_includes_retry_after(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch(
            "flow.get_calendar",
            side_effect=flow.MarketDataError("provider throttled", retry_after=45),
        ),
    ):
        response = client.get("/api/calendar/AAPL")

    assert response.status_code == 503
    assert response.json() == {"detail": "provider throttled"}
    assert response.headers["retry-after"] == "45"


def test_cache_info_outage_is_a_clean_503(client):
    with patch(
        "db.get_cache_stats",
        side_effect=psycopg2.OperationalError("refused at db.internal:5432"),
    ):
        response = client.get("/api/cache-info")

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "db.internal" not in response.text


def test_cache_info_unexpected_error_is_a_generic_500(client):
    with patch(
        "db.get_cache_stats",
        side_effect=ValueError("secret internals must not leak"),
    ):
        response = client.get("/api/cache-info")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret internals" not in response.text


# ---------------------------------------------------------------------------
# Response shape: correlation IDs and compression
# ---------------------------------------------------------------------------


def test_router_error_responses_carry_a_generated_correlation_id(client):
    # Errors raised inside the router (404/405) pass through the tracing
    # middleware, so they always carry a generated correlation ID.
    responses = [
        client.get("/api/definitely-not-a-route"),
        client.post("/health"),
    ]

    for response in responses:
        correlation_id = response.headers.get("X-Correlation-ID")
        assert correlation_id, "router errors must carry a correlation ID"
        # Middleware-generated IDs are canonical UUIDs.
        assert str(uuid.UUID(correlation_id)) == correlation_id


def test_valid_correlation_id_is_echoed_on_router_errors(client):
    response = client.get(
        "/api/definitely-not-a-route", headers={"X-Correlation-ID": "trace-edge-1"}
    )

    assert response.status_code == 404
    assert response.headers["X-Correlation-ID"] == "trace-edge-1"


def test_large_json_response_is_gzipped_and_small_one_is_not(client):
    large_payload = {"symbol": "AAPL", "note": "x" * 2000}
    small_payload = {"symbol": "AAPL", "pe_ratio": 25.5}

    with patch("db.get_cached_data", return_value=large_payload):
        large = client.get("/api/fundamentals/AAPL")
    assert large.status_code == 200
    assert large.headers["content-encoding"] == "gzip"
    assert large.json() == large_payload

    with patch("db.get_cached_data", return_value=small_payload):
        small = client.get("/api/fundamentals/AAPL")
    assert small.status_code == 200
    assert "content-encoding" not in small.headers
    assert small.json() == small_payload


def test_unknown_route_and_wrong_method_return_json_details(client):
    not_found = client.get("/api/definitely-not-a-route")
    assert not_found.status_code == 404
    assert not_found.json() == {"detail": "Not Found"}

    wrong_method = client.post("/health")
    assert wrong_method.status_code == 405
    assert wrong_method.json() == {"detail": "Method Not Allowed"}
