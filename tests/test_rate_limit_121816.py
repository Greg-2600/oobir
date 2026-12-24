"""Offline tests for slowapi rate-limit rejection responses."""

import json
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi.errors import RateLimitExceeded
from starlette.requests import Request as StarletteRequest

import flow_api
from rate_limit import limiter, rate_limit_exceeded_handler

limited_app = FastAPI()
limited_app.state.limiter = limiter
limited_app.add_exception_handler(
    RateLimitExceeded,
    rate_limit_exceeded_handler,  # type: ignore[arg-type]
)


@limited_app.get("/limited")
@limiter.limit("2/minute")
def limited(request: Request):
    return {"ok": True}


@pytest.fixture(autouse=True)
def reset_limiter():
    """Keep shared in-memory rate-limit counters isolated per test."""
    limiter.reset()
    yield
    limiter.reset()


def test_exceeded_limit_returns_json_detail_and_retry_after():
    """A 429 uses the API's JSON detail body and includes Retry-After."""
    client = TestClient(limited_app)
    assert client.get("/limited").status_code == 200
    assert client.get("/limited").status_code == 200
    response = client.get("/limited")

    assert response.status_code == 429
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert set(body) == {"detail"}
    assert body["detail"].startswith("Rate limit exceeded")
    retry_after = response.headers["Retry-After"]
    assert retry_after.isdigit()
    assert 0 <= int(retry_after) <= 60


def test_handler_without_limit_context_returns_json_without_retry_after():
    """A rejection without window context still uses the standard JSON body."""
    request = StarletteRequest(
        {
            "type": "http",
            "method": "GET",
            "path": "/limited",
            "headers": [],
            "query_string": b"",
        }
    )
    exc = SimpleNamespace(status_code=429, detail="2 per 1 minute")

    response = rate_limit_exceeded_handler(request, exc)  # type: ignore[arg-type]

    assert response.status_code == 429
    assert json.loads(response.body) == {
        "detail": "Rate limit exceeded: 2 per 1 minute"
    }
    assert "Retry-After" not in response.headers


def test_app_uses_the_custom_rate_limit_handler():
    """The FastAPI app wires rejections through the repository handler."""
    assert flow_api.app.exception_handlers[RateLimitExceeded] is (
        rate_limit_exceeded_handler
    )


@limited_app.get("/independent-a")
@limiter.limit("1/minute")
def independent_a(request: Request):
    return {"ok": "a"}


@limited_app.get("/independent-b")
@limiter.limit("1/minute")
def independent_b(request: Request):
    return {"ok": "b"}


def test_separate_keys_counted_independently():
    """Different endpoints or keys track limits independently."""
    client = TestClient(limited_app)
    # Hit endpoint A once (exhausts its 1/minute limit)
    assert client.get("/independent-a").status_code == 200
    assert client.get("/independent-a").status_code == 429

    # Endpoint B should still be accessible (independent counter/key)
    assert client.get("/independent-b").status_code == 200
    assert client.get("/independent-b").status_code == 429


@limited_app.get("/zero-limit")
@limiter.limit("0/minute")
def zero_limit(request: Request):
    return {"ok": True}


def test_zero_or_disabled_limits():
    """Zero or restrictive limits immediately trigger rate limiting."""
    client = TestClient(limited_app)
    response = client.get("/zero-limit")
    assert response.status_code == 429
    body = response.json()
    assert "detail" in body
    assert "Retry-After" in response.headers


def test_window_expiry_and_retry_after_fallback(monkeypatch):
    """Window expiry and missing view_rate_limit state are handled gracefully."""
    # Test retry_after_seconds when request.state.view_rate_limit is None
    request = StarletteRequest(
        {
            "type": "http",
            "method": "GET",
            "path": "/limited",
            "headers": [],
            "query_string": b"",
        }
    )
    from rate_limit import _retry_after_seconds

    assert _retry_after_seconds(request) is None

    # Test window reset calculation when view_rate_limit is present
    request.state.view_rate_limit = ("1 per 1 minute", ("127.0.0.1",))

    # Mock limiter.limiter.get_window_stats to return a past or future timestamp
    mock_internal = SimpleNamespace(
        get_window_stats=lambda *args, **kwargs: (time.time() - 10, 0)
    )
    monkeypatch.setattr(limiter, "_limiter", mock_internal, raising=False)
    # Slowapi's Limiter accesses self._limiter or self.limiter property
    try:
        monkeypatch.setattr(
            limiter.__class__, "limiter", property(lambda self: mock_internal)
        )
    except Exception:
        pass

    retry_str = _retry_after_seconds(request)
    assert retry_str is not None
    assert int(retry_str) >= 0
