"""pytest configuration: configure test environment and shared fixtures."""

import os
import sys
from pathlib import Path

TEST_API_KEY = "test-api-key-12345"
os.environ.setdefault("OOBIR_API_KEYS", TEST_API_KEY)
os.environ.setdefault("OOBIR_ENV", "test")
os.environ["OOBIR_AUTH_ENABLED"] = "true"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import flow_api

flow_api.API_KEYS.add(TEST_API_KEY)

# ---------------------------------------------------------------------------
# Patch TestClient so every test client automatically gets the test API key.
# ---------------------------------------------------------------------------
from fastapi.testclient import TestClient as _TC

_original_tc_init = _TC.__init__


def _patched_tc_init(self, app, **kwargs):
    headers = dict(kwargs.get("headers") or {})
    if "x-api-key" not in {k.lower() for k in headers}:
        headers["X-API-Key"] = TEST_API_KEY
    kwargs["headers"] = headers
    _original_tc_init(self, app, **kwargs)


_TC.__init__ = _patched_tc_init


# ---------------------------------------------------------------------------
# db module global state — use a temp file so tests don't hit real cache.db
# ---------------------------------------------------------------------------
import tempfile

with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as _test_db_file:
    _test_db_path = Path(_test_db_file.name)

import db as _db_module

# The import above opened a connection to the real cache.db; close it before
# redirecting the module at the temporary test database.
if _db_module._conn is not None:
    _db_module._conn.close()
_db_module.DB_FILE = _test_db_path
_db_module._conn = None


@pytest.fixture(scope="session")
def api_key_header():
    """Return the X-API-Key header dict for test authentication."""
    return {"X-API-Key": TEST_API_KEY}


@pytest.fixture(scope="function", autouse=True)
def enable_ai_for_legacy_modules(request, monkeypatch):
    """Legacy AI route tests predate the opt-in default; keep them explicit."""
    module = getattr(request, "module", None)
    filename = Path(getattr(module, "__file__", "")).name
    if filename == "test_web_ui_integration.py":
        monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
        monkeypatch.delenv("OOBIR_LLM_BACKEND", raising=False)


@pytest.fixture(scope="function", autouse=True)
def reset_llm_backends():
    """Keep the process-wide LLM backend registry isolated per test."""
    import llm_backends

    with llm_backends._LOCK:
        llm_backends._BACKENDS.clear()
        llm_backends._DEFAULT = None
    yield
    with llm_backends._LOCK:
        llm_backends._BACKENDS.clear()
        llm_backends._DEFAULT = None


@pytest.fixture(scope="function", autouse=True)
def reset_test_db():
    """Reset the SQLite connection and clear cache before each test."""
    if _db_module._conn is not None:
        try:
            _db_module._conn.close()
        except Exception:
            pass
    _db_module._conn = None
    with _db_module._lru_lock:
        _db_module._lru_cache.clear()
    try:
        conn = _db_module._get_conn()
        conn.execute("DELETE FROM cache")
        conn.commit()
        conn.close()
    except Exception:
        pass
    _db_module._conn = None
    yield
    if _db_module._conn is not None:
        try:
            _db_module._conn.close()
        except Exception:
            pass
    _db_module._conn = None
    with _db_module._lru_lock:
        _db_module._lru_cache.clear()
