"""Offline edge tests for routers/strategy.py via the FastAPI TestClient.

These tests drive the real ``flow_api.app`` with every database, market data,
and network dependency mocked: valid trading-strategy and decision-engine
requests, missing and invalid parameters, unknown symbols, and the classified
error responses (503 with Retry-After, stale-cache fallback, generic 500s
without exception-text leaks). No network access is required.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import psycopg2
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api_errors
import flow
import flow_api


@pytest.fixture
def client():
    """Return a TestClient for the assembled app (conftest injects the API key)."""
    return TestClient(flow_api.app)


STRATEGY_PAYLOAD = {
    "ticker": "AAPL",
    "strategy_type": "LONG",
    "confidence": "MEDIUM",
    "entry_target": 180.0,
    "exit_targets": [190.0, 200.0],
    "stop_loss": 170.0,
    "timeframe": "swing",
    "signals": ["RSI approaching oversold"],
}

DECISION_PAYLOAD = {
    "symbol": "AAPL",
    "action": "buy",
    "action_label": "Buy",
    "score": 42.0,
    "base_score": 40.0,
    "confidence": "MEDIUM",
    "risk_gates": {"weak_data": False},
    "reason_codes": ["momentum_positive"],
    "metrics": {"data_points": 60},
    "component_scores": {"momentum": 30.0},
    "portfolio_adjustments": {"tickers": [], "sector_penalty": 0.0},
}


# ---------------------------------------------------------------------------
# Trading strategy: valid requests
# ---------------------------------------------------------------------------


def test_trading_strategy_valid_request_returns_payload_and_caches_it(client):
    with (
        patch("db.get_cached_data", return_value=None) as cached,
        patch("db.set_cached_data") as store,
        patch("flow.get_trading_strategy", return_value=STRATEGY_PAYLOAD) as strategy,
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 200
    assert response.json() == STRATEGY_PAYLOAD
    cached.assert_called_once_with("trading-strategy", "AAPL")
    strategy.assert_called_once_with("AAPL")
    store.assert_called_once_with("trading-strategy", STRATEGY_PAYLOAD, "AAPL")


def test_trading_strategy_json_string_payload_is_parsed_before_serving(client):
    # The flow helper serializes the strategy as a JSON string; the route must
    # serve the decoded object, not the raw string.
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch(
            "flow.get_trading_strategy",
            return_value=json.dumps(STRATEGY_PAYLOAD),
        ),
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 200
    assert response.json() == STRATEGY_PAYLOAD


def test_trading_strategy_cached_hit_skips_the_provider(client):
    with (
        patch("db.get_cached_data", return_value=STRATEGY_PAYLOAD) as cached,
        patch("flow.get_trading_strategy") as strategy,
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 200
    assert response.json() == STRATEGY_PAYLOAD
    cached.assert_called_once_with("trading-strategy", "AAPL")
    strategy.assert_not_called()


# ---------------------------------------------------------------------------
# Trading strategy: missing and invalid parameters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/trading-strategy",
        "/api/trading-strategy/",
    ],
)
def test_trading_strategy_missing_symbol_is_404(client, path):
    with patch("flow.get_trading_strategy") as strategy:
        response = client.get(path)

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
    strategy.assert_not_called()


@pytest.mark.parametrize("symbol", ["BAD SYMBOL", "AAPL;DROP", "TOOLONGSYMBOL123456"])
def test_trading_strategy_invalid_symbol_is_rejected_before_provider(client, symbol):
    with (
        patch("db.get_cached_data") as cached,
        patch("flow.get_trading_strategy") as strategy,
    ):
        response = client.get(f"/api/trading-strategy/{symbol}")

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    cached.assert_not_called()
    strategy.assert_not_called()


def test_trading_strategy_wrong_method_is_405(client):
    with patch("flow.get_trading_strategy") as strategy:
        response = client.post("/api/trading-strategy/AAPL")

    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}
    strategy.assert_not_called()


# ---------------------------------------------------------------------------
# Trading strategy: unknown symbols and error responses
# ---------------------------------------------------------------------------


def test_trading_strategy_unknown_symbol_market_failure_is_503_with_retry_after(
    client,
):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.get_stale_cached_data", return_value=None),
        patch(
            "flow.get_trading_strategy",
            side_effect=flow.MarketDataError("provider down", retry_after=30),
        ),
    ):
        response = client.get("/api/trading-strategy/UNKNOWN")

    assert response.status_code == 503
    assert response.json() == {"detail": "provider down"}
    assert response.headers["retry-after"] == "30"


def test_trading_strategy_stale_cache_is_served_after_market_data_failure(client):
    stale = {"ticker": "AAPL", "strategy_type": "WAIT", "confidence": "LOW"}
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.get_stale_cached_data", return_value=stale) as stale_read,
        patch("db.set_cached_data") as store,
        patch(
            "flow.get_trading_strategy",
            side_effect=flow.MarketDataError("provider down"),
        ),
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 200
    assert response.json() == stale
    stale_read.assert_called_once_with("trading-strategy", "AAPL")
    store.assert_not_called()


def test_trading_strategy_unexpected_error_is_a_generic_500(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch(
            "flow.get_trading_strategy",
            side_effect=RuntimeError("secret internals must not leak"),
        ),
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret internals" not in response.text


def test_trading_strategy_unreadable_payload_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch("flow.get_trading_strategy", return_value="not-json"),
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.MARKET_DATA_UNREADABLE}
    assert "not-json" not in response.text


def test_trading_strategy_unavailable_dependency_is_503(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch(
            "flow.get_trading_strategy",
            side_effect=ConnectionError("refused at provider.internal:443"),
        ),
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "provider.internal" not in response.text


def test_trading_strategy_http_exception_keeps_its_status_and_detail(client):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch(
            "flow.get_trading_strategy",
            side_effect=HTTPException(status_code=422, detail="insufficient history"),
        ),
    ):
        response = client.get("/api/trading-strategy/AAPL")

    assert response.status_code == 422
    assert response.json() == {"detail": "insufficient history"}


# ---------------------------------------------------------------------------
# Decision engine: valid requests and portfolio parsing
# ---------------------------------------------------------------------------


def test_decision_engine_valid_request_returns_payload(client):
    with patch(
        "flow_api.get_decision_engine_payload", return_value=DECISION_PAYLOAD
    ) as payload:
        response = client.get("/api/decision-engine/AAPL")

    assert response.status_code == 200
    assert response.json() == DECISION_PAYLOAD
    payload.assert_called_once_with("AAPL", [])


def test_decision_engine_lowercase_symbol_is_uppercased(client):
    with patch(
        "flow_api.get_decision_engine_payload", return_value=DECISION_PAYLOAD
    ) as payload:
        response = client.get("/api/decision-engine/aapl")

    assert response.status_code == 200
    payload.assert_called_once_with("AAPL", [])


@pytest.mark.parametrize(
    ("portfolio", "expected"),
    [
        ("", []),
        ("MSFT", ["MSFT"]),
        ("msft, NVDA ,AAPL", ["MSFT", "NVDA"]),
        ("aapl", []),
        ("MSFT,msft", ["MSFT"]),
        (",".join(f"T{index}" for index in range(15)), [f"T{i}" for i in range(12)]),
    ],
)
def test_decision_engine_portfolio_is_parsed_deduped_and_capped(
    client, portfolio, expected
):
    with patch(
        "flow_api.get_decision_engine_payload", return_value=DECISION_PAYLOAD
    ) as payload:
        response = client.get(
            "/api/decision-engine/AAPL", params={"portfolio": portfolio}
        )

    assert response.status_code == 200
    payload.assert_called_once_with("AAPL", expected)


@pytest.mark.parametrize("portfolio", ["not valid", "BAD_SYMBOL", "MSFT,;DROP"])
def test_decision_engine_invalid_portfolio_is_400_before_payload(client, portfolio):
    with patch("flow_api.get_decision_engine_payload") as payload:
        response = client.get(
            "/api/decision-engine/AAPL", params={"portfolio": portfolio}
        )

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    payload.assert_not_called()


# ---------------------------------------------------------------------------
# Decision engine: missing and invalid parameters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/decision-engine",
        "/api/decision-engine/",
    ],
)
def test_decision_engine_missing_symbol_is_404(client, path):
    with patch("flow_api.get_decision_engine_payload") as payload:
        response = client.get(path)

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
    payload.assert_not_called()


@pytest.mark.parametrize("symbol", ["BAD SYMBOL", "AAPL;DROP", "TOOLONGSYMBOL123456"])
def test_decision_engine_invalid_symbol_is_rejected_before_payload(client, symbol):
    with patch("flow_api.get_decision_engine_payload") as payload:
        response = client.get(f"/api/decision-engine/{symbol}")

    assert response.status_code == 400
    assert response.json() == {"detail": api_errors.INVALID_SYMBOL_DETAIL}
    payload.assert_not_called()


def test_decision_engine_wrong_method_is_405(client):
    with patch("flow_api.get_decision_engine_payload") as payload:
        response = client.post("/api/decision-engine/AAPL")

    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}
    payload.assert_not_called()


# ---------------------------------------------------------------------------
# Decision engine: unknown symbols and error responses
# ---------------------------------------------------------------------------


def test_decision_engine_unknown_symbol_market_failure_is_503_with_retry_after(client):
    with patch(
        "flow_api.get_decision_engine_payload",
        side_effect=flow.MarketDataError("provider down", retry_after=45),
    ) as payload:
        response = client.get("/api/decision-engine/UNKNOWN")

    assert response.status_code == 503
    assert response.json() == {"detail": "provider down"}
    assert response.headers["retry-after"] == "45"
    payload.assert_called_once_with("UNKNOWN", [])


def test_decision_engine_unexpected_error_is_a_generic_500(client):
    with patch(
        "flow_api.get_decision_engine_payload",
        side_effect=RuntimeError("secret internals must not leak"),
    ):
        response = client.get("/api/decision-engine/AAPL")

    assert response.status_code == 500
    assert response.json() == {"detail": api_errors.INTERNAL_ERROR}
    assert "secret internals" not in response.text


def test_decision_engine_unavailable_dependency_is_503(client):
    with patch(
        "flow_api.get_decision_engine_payload",
        side_effect=psycopg2.OperationalError("refused at db.internal:5432"),
    ):
        response = client.get("/api/decision-engine/AAPL")

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.SERVICE_UNAVAILABLE}
    assert "db.internal" not in response.text


def test_decision_engine_unreadable_payload_is_503(client):
    with patch(
        "flow_api.get_decision_engine_payload",
        side_effect=json.JSONDecodeError("bad market data", "doc", 0),
    ):
        response = client.get("/api/decision-engine/AAPL")

    assert response.status_code == 503
    assert response.json() == {"detail": api_errors.MARKET_DATA_UNREADABLE}


def test_decision_engine_http_exception_keeps_its_status_and_detail(client):
    with patch(
        "flow_api.get_decision_engine_payload",
        side_effect=HTTPException(status_code=422, detail="insufficient history"),
    ):
        response = client.get("/api/decision-engine/AAPL")

    assert response.status_code == 422
    assert response.json() == {"detail": "insufficient history"}
