"""Offline guard for the FastAPI / OpenTelemetry get_logger crash.

A newer FastAPI enables native telemetry and calls
``get_logger(name, version, provider)`` positionally. OpenTelemetry builds
that accept only the name that way raise TypeError on the first request.
No model calls and no network.
"""

import builtins
import inspect

from fastapi.testclient import TestClient

import fastapi_app
import flow_api


def test_health_request_does_not_raise(monkeypatch):
    """A request through the application no longer raises the telemetry TypeError."""
    monkeypatch.delenv("OOBIR_AI_ENABLED", raising=False)

    with TestClient(flow_api.app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["service"] == "oobir-api"
    if fastapi_app._disable_native_telemetry():
        assert flow_api.app._telemetry["tracing"] is False
        assert flow_api.app._telemetry["metrics"] is False
        assert flow_api.app._telemetry["logs"] is False


def test_build_fastapi_disables_telemetry_when_get_logger_rejects_positional(
    monkeypatch,
):
    from opentelemetry import logs

    def reject_positional(name, *args, **kwargs):
        del name, kwargs
        if args:
            raise TypeError("positional")

    monkeypatch.setattr(logs, "get_logger", reject_positional)
    app = fastapi_app.build_fastapi(title="compat")
    telemetry = app._telemetry
    assert telemetry["tracing"] is False
    assert telemetry["metrics"] is False
    assert telemetry["logs"] is False

    @app.get("/health")
    def health():
        return {"ok": True}

    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_build_fastapi_keeps_telemetry_when_the_positional_call_works(monkeypatch):
    from opentelemetry import logs

    monkeypatch.setattr(logs, "get_logger", lambda *args, **kwargs: None)
    app = fastapi_app.build_fastapi(title="compat")
    telemetry = app._telemetry
    assert telemetry["tracing"] is True
    assert telemetry["metrics"] is True
    assert telemetry["logs"] is True


def test_disable_native_telemetry_falls_back_to_deprecated_logs(monkeypatch):
    from opentelemetry import _logs

    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "opentelemetry.logs":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    def reject_positional(name, *args, **kwargs):
        del name, kwargs
        if args:
            raise TypeError("positional")

    telemetry = inspect.Parameter(
        "telemetry", inspect.Parameter.KEYWORD_ONLY, default=None
    )
    signature = inspect.Signature(parameters=[telemetry])
    monkeypatch.setattr(builtins, "__import__", guarded)
    monkeypatch.setattr(fastapi_app.inspect, "signature", lambda _func: signature)
    monkeypatch.setattr(_logs, "get_logger", reject_positional)

    assert fastapi_app._disable_native_telemetry() is True


def test_build_fastapi_keeps_an_explicit_telemetry_setting():
    app = fastapi_app.build_fastapi(
        title="compat",
        telemetry={"tracing": True, "metrics": True, "logs": False},
    )
    assert app._telemetry["tracing"] is True
    assert app._telemetry["metrics"] is True
    assert app._telemetry["logs"] is False

    @app.get("/ping")
    def ping():
        return {"ok": True}

    with TestClient(app) as client:
        response = client.get("/ping")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_build_fastapi_omits_telemetry_when_the_argument_is_absent(monkeypatch):
    captured = {}

    def fake_fastapi(**kwargs):
        captured.update(kwargs)
        return "app"

    monkeypatch.setattr(
        fastapi_app.inspect, "signature", lambda _func: inspect.Signature()
    )
    monkeypatch.setattr(fastapi_app, "FastAPI", fake_fastapi)

    assert fastapi_app.build_fastapi(title="compat") == "app"
    assert captured == {"title": "compat"}


def test_build_fastapi_omits_telemetry_when_opentelemetry_logs_are_missing(monkeypatch):
    captured = {}

    def fake_fastapi(**kwargs):
        captured.update(kwargs)
        return "app"

    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name in ("opentelemetry.logs", "opentelemetry._logs"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    telemetry = inspect.Parameter(
        "telemetry", inspect.Parameter.KEYWORD_ONLY, default=None
    )
    signature = inspect.Signature(parameters=[telemetry])
    monkeypatch.setattr(builtins, "__import__", guarded)
    monkeypatch.setattr(fastapi_app.inspect, "signature", lambda _func: signature)
    monkeypatch.setattr(fastapi_app, "FastAPI", fake_fastapi)

    assert fastapi_app.build_fastapi(title="compat") == "app"
    assert captured == {"title": "compat"}
