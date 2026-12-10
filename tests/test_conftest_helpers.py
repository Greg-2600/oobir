"""Unit tests for the shared fixtures in ``tests/conftest.py``."""

import importlib

import pytest
from fastapi.testclient import TestClient

import db
import flow_api


def test_api_key_header_fixture_returns_test_key(api_key_header):
    conftest = importlib.import_module("conftest")
    assert api_key_header == {"X-API-Key": conftest.TEST_API_KEY}


def test_test_client_defaults_to_api_key_header():
    conftest = importlib.import_module("conftest")
    client = TestClient(flow_api.app)
    assert client.headers["x-api-key"] == conftest.TEST_API_KEY


def test_reset_test_db_ignores_connection_cleanup_failures(monkeypatch):
    conftest = importlib.import_module("conftest")

    class BrokenConnection:
        def close(self):
            raise RuntimeError("connection already closed")

    def broken_get_conn():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(db, "_conn", BrokenConnection())
    monkeypatch.setattr(db, "_get_conn", broken_get_conn)

    fixture = conftest.reset_test_db.__wrapped__()
    next(fixture)
    with pytest.raises(StopIteration):
        next(fixture)


def test_reset_test_db_ignores_teardown_close_failures(monkeypatch):
    conftest = importlib.import_module("conftest")

    class BrokenConnection:
        def close(self):
            raise RuntimeError("connection already closed")

    fixture = conftest.reset_test_db.__wrapped__()
    next(fixture)
    monkeypatch.setattr(db, "_conn", BrokenConnection())
    with pytest.raises(StopIteration):
        next(fixture)
