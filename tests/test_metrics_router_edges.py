"""Offline edge tests for routers/metrics.py, the /metrics Prometheus endpoint.

The router is exercised two ways: on a bare app that mounts only the metrics
router, where the collectors are empty and every rendered value is pinned, and
on the full ``flow_api.app`` for the API-key restrictions. The native
telemetry gauge is covered across missing, non-mapping, and mixed component
states. Everything runs in-process with mocked state; no network access.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import fastapi_app
import flow_api
import request_metrics
from request_metrics import (
    PROMETHEUS_CONTENT_TYPE,
    DependencyHealthMetrics,
    RequestMetrics,
)
from routers.metrics import _native_telemetry_metric
from routers.metrics import router as metrics_router

TELEMETRY_GAUGE = "oobir_fastapi_native_telemetry_enabled"
SAMPLE_LINE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*(\{[^{}\n]*\})? \S+$")


@pytest.fixture
def isolated(monkeypatch):
    """Mount only the metrics router with empty, deterministic collectors."""
    requests = RequestMetrics()
    health = DependencyHealthMetrics()
    monkeypatch.setattr(flow_api, "REQUEST_METRICS", requests)
    monkeypatch.setattr(request_metrics, "DEPENDENCY_HEALTH", health)
    # Pin the gauge source so the response never depends on this process's
    # FastAPI/OpenTelemetry build.
    monkeypatch.setattr(flow_api.app, "_telemetry", None, raising=False)
    app = fastapi_app.build_fastapi(title="metrics-router-under-test")
    app.include_router(metrics_router)
    return SimpleNamespace(client=TestClient(app), requests=requests, health=health)


# ---------------------------------------------------------------------------
# Response format and empty counters
# ---------------------------------------------------------------------------


def test_empty_counters_render_families_without_samples(isolated):
    response = isolated.client.get("/metrics")

    assert response.status_code == 200
    body = response.text
    for line in (
        "# HELP oobir_http_requests_total ",
        "# TYPE oobir_http_requests_total counter",
        "# HELP oobir_http_request_errors_total ",
        "# TYPE oobir_http_request_errors_total counter",
        "# HELP oobir_http_request_duration_seconds ",
        "# TYPE oobir_http_request_duration_seconds summary",
        "# HELP oobir_dependency_up ",
        "# TYPE oobir_dependency_up gauge",
        "# HELP oobir_dependency_last_check_latency_seconds ",
        "# TYPE oobir_dependency_last_check_latency_seconds gauge",
        "# HELP oobir_dependency_last_success_timestamp_seconds ",
        "# TYPE oobir_dependency_last_success_timestamp_seconds gauge",
    ):
        assert line in body
    # With empty counters and no telemetry mapping, only comments remain.
    assert [
        line for line in body.splitlines() if line and not line.startswith("#")
    ] == []
    assert body.endswith("\n")


def test_recorded_samples_render_well_formed_exposition_lines(isolated):
    isolated.requests.record("GET", "/metrics", 200, 0.25)
    isolated.requests.record("POST", "/api/analyze", 503, 0.75)

    response = isolated.client.get("/metrics")

    assert response.status_code == 200
    sample_lines = [
        line for line in response.text.splitlines() if line and not line.startswith("#")
    ]
    assert sample_lines, "expected at least one sample line"
    for line in sample_lines:
        assert SAMPLE_LINE.match(line), line
        _, _, value = line.rpartition(" ")
        float(value)
    assert (
        'oobir_http_requests_total{method="GET",route="/metrics",status_class="2xx"} 1'
        in response.text
    )
    assert (
        'oobir_http_request_errors_total{method="POST",route="/api/analyze",'
        'status_class="5xx"} 1' in response.text
    )


def test_body_concatenates_request_dependency_and_telemetry_sections(
    isolated, monkeypatch
):
    isolated.requests.record("GET", "/health", 200, 0.5)
    monkeypatch.setattr(
        flow_api.app,
        "_telemetry",
        {"tracing": True, "metrics": False, "logs": False},
        raising=False,
    )

    body = isolated.client.get("/metrics").text

    request_section = isolated.requests.render()
    health_section = isolated.health.render()
    assert body.startswith(request_section)
    tail = body[len(request_section) :]
    assert tail.startswith(health_section)
    gauge_section = tail[len(health_section) :]
    assert "# HELP " + TELEMETRY_GAUGE + " " in gauge_section
    assert "# TYPE " + TELEMETRY_GAUGE + " gauge" in gauge_section
    assert gauge_section.splitlines()[-1] == f"{TELEMETRY_GAUGE} 1"
    assert gauge_section.endswith("\n")


def test_content_type_is_prometheus_text(isolated):
    response = isolated.client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"] == PROMETHEUS_CONTENT_TYPE
    assert PROMETHEUS_CONTENT_TYPE == "text/plain; version=0.0.4; charset=utf-8"


# ---------------------------------------------------------------------------
# Method restrictions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_non_get_methods_are_rejected_on_the_bare_router(isolated, method):
    response = getattr(isolated.client, method)("/metrics")

    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}


def test_non_get_method_is_rejected_after_authentication(api_key_header):
    client = TestClient(flow_api.app, headers=api_key_header)

    response = client.post("/metrics")

    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}


# ---------------------------------------------------------------------------
# Native telemetry gauge edge states
# ---------------------------------------------------------------------------


def test_gauge_is_omitted_without_a_telemetry_attribute(monkeypatch):
    if hasattr(flow_api.app, "_telemetry"):
        monkeypatch.delattr(flow_api.app, "_telemetry")

    assert _native_telemetry_metric() == ""


@pytest.mark.parametrize("telemetry", [None, "tracing", ["tracing"], 7])
def test_gauge_is_omitted_for_non_mapping_values(monkeypatch, telemetry):
    monkeypatch.setattr(flow_api.app, "_telemetry", telemetry, raising=False)

    assert _native_telemetry_metric() == ""


def test_gauge_is_zero_when_every_component_is_disabled(monkeypatch):
    monkeypatch.setattr(
        flow_api.app,
        "_telemetry",
        {"tracing": False, "metrics": False, "logs": False},
        raising=False,
    )

    body = _native_telemetry_metric()

    assert "# TYPE " + TELEMETRY_GAUGE + " gauge" in body
    assert f"{TELEMETRY_GAUGE} 0\n" in body


def test_empty_telemetry_mapping_still_reports_zero(monkeypatch):
    monkeypatch.setattr(flow_api.app, "_telemetry", {}, raising=False)

    assert f"{TELEMETRY_GAUGE} 0\n" in _native_telemetry_metric()


@pytest.mark.parametrize(
    "telemetry",
    [
        {"tracing": True, "metrics": False, "logs": False},
        {"tracing": False, "metrics": True, "logs": False},
        {"tracing": False, "metrics": False, "logs": True},
    ],
)
def test_gauge_is_one_when_any_component_is_enabled(monkeypatch, telemetry):
    monkeypatch.setattr(flow_api.app, "_telemetry", telemetry, raising=False)

    assert f"{TELEMETRY_GAUGE} 1\n" in _native_telemetry_metric()


def test_gauge_ignores_components_outside_the_known_trio(monkeypatch):
    monkeypatch.setattr(
        flow_api.app,
        "_telemetry",
        {"tracing": False, "metrics": False, "logs": False, "extra": True},
        raising=False,
    )

    assert f"{TELEMETRY_GAUGE} 0\n" in _native_telemetry_metric()


# ---------------------------------------------------------------------------
# API-key restrictions on the assembled app
# ---------------------------------------------------------------------------


def test_missing_api_key_is_rejected():
    client = TestClient(flow_api.app, headers={"X-API-Key": ""})

    response = client.get("/metrics")

    assert response.status_code == 401
    assert response.json() == {"detail": "Missing X-API-Key header"}


def test_invalid_api_key_is_rejected():
    client = TestClient(flow_api.app, headers={"X-API-Key": "not-a-valid-key"})

    response = client.get("/metrics")

    assert response.status_code == 403
    assert response.json() == {"detail": "Invalid API key"}


def test_valid_api_key_is_accepted(api_key_header):
    client = TestClient(flow_api.app, headers=api_key_header)

    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"] == PROMETHEUS_CONTENT_TYPE
    assert "# TYPE oobir_http_requests_total counter" in response.text


def test_auth_disabled_allows_anonymous_metrics(monkeypatch):
    monkeypatch.setenv("OOBIR_AUTH_ENABLED", "false")
    client = TestClient(flow_api.app, headers={"X-API-Key": ""})

    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"] == PROMETHEUS_CONTENT_TYPE
    assert "# TYPE oobir_http_requests_total counter" in response.text
