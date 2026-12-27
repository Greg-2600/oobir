"""Tests for X-Correlation-ID validation in the tracing middleware."""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response

import flow_api


def _get_with_correlation_id(value):
    client = TestClient(flow_api.app)
    return client.get("/health", headers={"X-Correlation-ID": value})


def test_valid_correlation_id_is_echoed():
    valid_id = "abc.123_foo:bar-baz"
    response = _get_with_correlation_id(valid_id)

    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"] == valid_id


@pytest.mark.parametrize(
    "invalid_id",
    ["", "   ", "x" * 300, "invalid id with spaces"],
    ids=["empty", "whitespace-only", "overly-long", "spaces"],
)
def test_invalid_correlation_id_is_replaced_with_generated_id(invalid_id):
    response = _get_with_correlation_id(invalid_id)

    assert response.status_code == 200
    returned_id = response.headers["X-Correlation-ID"]
    assert returned_id != invalid_id
    assert returned_id == str(uuid.UUID(returned_id))


def test_control_character_correlation_id_is_replaced_with_generated_id():
    # A synthetic ASGI scope bypasses HTTP clients' rejection of control bytes.
    incoming_id = "bad\x01id"
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/health",
            "query_string": b"",
            "headers": [(b"x-correlation-id", incoming_id.encode("latin-1"))],
            "root_path": "",
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
            "http_version": "1.1",
        }
    )

    async def call_next(_request):
        return Response(status_code=200)

    response = asyncio.run(flow_api.add_correlation_id(request, call_next))

    assert response.status_code == 200
    returned_id = response.headers["X-Correlation-ID"]
    assert returned_id != incoming_id
    assert returned_id == str(uuid.UUID(returned_id))


def test_missing_correlation_id_is_generated():
    client = TestClient(flow_api.app)
    first_response = client.get("/health")
    second_response = client.get("/health")

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    first_id = first_response.headers["X-Correlation-ID"]
    second_id = second_response.headers["X-Correlation-ID"]
    assert first_id == str(uuid.UUID(first_id))
    assert second_id == str(uuid.UUID(second_id))
    assert first_id != second_id
