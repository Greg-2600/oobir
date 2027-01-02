"""Offline health-route coverage for the system router."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import db_timescale
import flow_api
from routers import system as system_routes


@pytest.fixture
def client():
    """Return a client for the application containing the system router."""
    return TestClient(flow_api.app)


def _clear_optional_configuration(monkeypatch):
    for name in (
        "OOBIR_AI_ENABLED",
        "OOBIR_LLM_BACKEND",
        "OOBIR_LLM_BASE_URL",
        "OOBIR_LLM_MODEL",
        "OOBIR_LLM_API_KEY",
        "OPENAI_API_KEY",
        *db_timescale.PG_ENV_VARS,
    ):
        monkeypatch.delenv(name, raising=False)


def test_basic_health_routes_keep_stable_shape_without_optional_ai(client, monkeypatch):
    """Both basic health routes stay available when optional AI is absent."""
    _clear_optional_configuration(monkeypatch)
    expected_ai = {
        "ai_enabled": False,
        "ai_backend": "none",
        "ollama_status": "disabled",
    }

    with patch("requests.get") as request_get:
        api_response = client.get("/api/health")
        legacy_response = client.get("/health")

    assert api_response.status_code == 200
    assert api_response.json() == {
        "status": "ok",
        "service": "OOBIR Stock Analysis API",
        **expected_ai,
    }
    assert legacy_response.status_code == 200
    assert legacy_response.json() == {
        "status": "healthy",
        "service": "oobir-api",
        "ollama_configured": flow_api.OLLAMA_HOST,
        **expected_ai,
    }
    request_get.assert_not_called()


def test_ollama_health_connection_failure_has_stable_error_shape(client):
    """An unreachable optional Ollama service returns a sanitized 503 payload."""
    import requests

    with patch(
        "requests.get", side_effect=requests.exceptions.ConnectionError("offline")
    ) as request_get:
        response = client.get("/health/ollama")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unhealthy",
        "ollama_host": flow_api.OLLAMA_HOST,
        "ollama_reachable": False,
        "error": "Cannot connect to Ollama",
        "detail": "Cannot connect to Ollama",
    }
    assert "offline" not in response.text
    request_get.assert_called_once_with(f"{flow_api.OLLAMA_HOST}/api/tags", timeout=5)


def test_dependency_health_without_optional_configuration_is_offline(
    client, monkeypatch
):
    """Missing AI and Timescale settings don't trigger provider or DB access."""
    _clear_optional_configuration(monkeypatch)

    with (
        patch("requests.get") as request_get,
        patch.object(
            system_routes.db,
            "check_cache_health",
            return_value={"status": "ok", "stats": {"total_entries": 0}},
        ),
        patch.object(db_timescale, "get_conn") as get_conn,
        patch.object(system_routes, "_probe_yfinance", return_value=True),
        patch.object(
            system_routes,
            "_ml_model_status",
            return_value={
                "status": "missing",
                "note": "No saved model; predictions use the trend baseline.",
            },
        ),
    ):
        response = client.get("/health/deps")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "ai_enabled": False,
        "ai_backend": "none",
        "ml_model": {
            "status": "missing",
            "note": "No saved model; predictions use the trend baseline.",
        },
        "dependencies": {
            "ollama": {"status": "disabled", "host": flow_api.OLLAMA_HOST},
            "cache": {"status": "ok", "stats": {"total_entries": 0}},
            "timescale": {"status": "unconfigured"},
            "yfinance": {"status": "healthy"},
        },
    }
    request_get.assert_not_called()
    get_conn.assert_not_called()


def test_dependency_health_reports_mocked_dependency_failures(client, monkeypatch):
    """A cache or Timescale outage produces the stable degraded response shape."""
    _clear_optional_configuration(monkeypatch)
    cache_error = {"status": "degraded", "error": "cache health check failed"}
    timescale_error = {
        "status": "degraded",
        "error": "database health check failed",
    }

    with (
        patch("requests.get") as request_get,
        patch.object(system_routes.db, "check_cache_health", return_value=cache_error),
        patch.object(
            system_routes.db_timescale, "check_health", return_value=timescale_error
        ),
        patch.object(system_routes, "_probe_yfinance", return_value=False),
        patch.object(
            system_routes,
            "_ml_model_status",
            return_value={"status": "missing", "note": "No saved model."},
        ),
    ):
        response = client.get("/health/deps")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "ai_enabled": False,
        "ai_backend": "none",
        "ml_model": {"status": "missing", "note": "No saved model."},
        "dependencies": {
            "ollama": {"status": "disabled", "host": flow_api.OLLAMA_HOST},
            "cache": cache_error,
            "timescale": timescale_error,
            "yfinance": {
                "status": "degraded",
                "note": "May still work but Yahoo Finance is slow/unavailable",
            },
        },
    }
    request_get.assert_not_called()
