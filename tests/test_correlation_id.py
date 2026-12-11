"""Tests for X-Correlation-ID validation in the tracing middleware."""

import uuid

from fastapi.testclient import TestClient

import flow_api


def _get_with_correlation_id(value):
    client = TestClient(flow_api.app)
    return client.get("/health", headers={"X-Correlation-ID": value})


def test_valid_correlation_id_is_echoed():
    valid_id = "abc.123_foo:bar-baz"
    response = _get_with_correlation_id(valid_id)

    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"] == valid_id


def test_invalid_correlation_id_is_replaced_with_generated_id():
    for invalid_id in ("x" * 300, "invalid id with spaces"):
        response = _get_with_correlation_id(invalid_id)

        assert response.status_code == 200
        returned_id = response.headers["X-Correlation-ID"]
        assert returned_id != invalid_id
        uuid.UUID(returned_id)
        assert returned_id == str(uuid.UUID(returned_id))


def test_missing_correlation_id_is_generated():
    client = TestClient(flow_api.app)
    response = client.get("/health")

    assert response.status_code == 200
    returned_id = response.headers["X-Correlation-ID"]
    assert returned_id == str(uuid.UUID(returned_id))
