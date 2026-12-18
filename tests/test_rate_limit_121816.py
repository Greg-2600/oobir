"""Offline tests for slowapi rate-limit rejection responses."""

import json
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
