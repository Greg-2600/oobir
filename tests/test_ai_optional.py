"""Offline tests for opt-in AI analysis and pluggable hosted backends."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow
import flow_api
import llm_backends

AI_ROUTES = [
    "/api/ai/fundamental-analysis/AAPL",
    "/api/ai/balance-sheet-analysis/AAPL",
    "/api/ai/income-stmt-analysis/AAPL",
    "/api/ai/technical-analysis/AAPL",
    "/api/ai/action-recommendation/AAPL",
    "/api/ai/action-recommendation-sentence/AAPL",
    "/api/ai/action-recommendation-word/AAPL",
    "/api/ai/news-sentiment/AAPL",
    "/api/ai/full-report/AAPL",
]


class FakeBackend:
    def __init__(self, name="mock", response="backend-response", error=None):
        self.name = name
        self.response = response
        self.error = error
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(message=SimpleNamespace(content=self.response))


@pytest.fixture(autouse=True)
def _ai_env_is_off_by_default(monkeypatch):
    for name in (
        "OOBIR_AI_ENABLED",
        "OOBIR_LLM_BACKEND",
        "OOBIR_LLM_BASE_URL",
        "OOBIR_LLM_MODEL",
        "OOBIR_LLM_API_KEY",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def client():
    return TestClient(flow_api.app)


@pytest.mark.parametrize("path", AI_ROUTES)
def test_ai_off_routes_return_503_without_calling_model(client, path):
    with (
        patch("db.get_cached_data", return_value=None),
        patch("flow._chat_completion") as chat,
    ):
        response = client.get(path)

    assert response.status_code == 503
    assert "disabled" in response.json()["detail"].lower()
    chat.assert_not_called()


def test_ai_off_still_serves_health_when_ollama_is_unreachable(client):
    with patch("requests.get", side_effect=ConnectionError("offline")):
        response = client.get("/api/health")

    body = response.json()
    assert response.status_code == 200
    assert body["ai_enabled"] is False
    assert body["ai_backend"] == "none"
    assert body["ollama_status"] == "disabled"


def test_health_deps_ignores_unreachable_ollama_when_ai_off(client):
    with (
        patch("requests.get", side_effect=ConnectionError("offline")),
        patch("db.check_cache_health", return_value={"status": "ok", "stats": {}}),
        patch("db_timescale.check_health", return_value={"status": "unconfigured"}),
        patch("yfinance.Ticker"),
    ):
        response = client.get("/health/deps")

    body = response.json()
    assert response.status_code == 200
    assert body["ai_enabled"] is False
    assert body["ai_backend"] == "none"
    assert body["dependencies"]["ollama"]["status"] == "disabled"


def test_health_lists_enabled_backend_and_ollama_status(client, monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    monkeypatch.setenv("OOBIR_LLM_BACKEND", "mock")
    llm_backends.register_backend(FakeBackend("mock"))

    with patch("requests.get", return_value=MagicMock(status_code=200)):
        response = client.get("/api/health")

    body = response.json()
    assert response.status_code == 200
    assert body["ai_enabled"] is True
    assert body["ai_backend"] == "mock"
    assert body["ollama_status"] == "healthy"


def test_health_deps_hosted_backend_does_not_require_ollama(client, monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    monkeypatch.setenv("OOBIR_LLM_BACKEND", "mock")
    llm_backends.register_backend(FakeBackend("mock"))

    with (
        patch("requests.get", side_effect=ConnectionError("offline")),
        patch("db.check_cache_health", return_value={"status": "ok", "stats": {}}),
        patch("db_timescale.check_health", return_value={"status": "unconfigured"}),
        patch("yfinance.Ticker"),
    ):
        response = client.get("/health/deps")

    body = response.json()
    assert response.status_code == 200
    assert body["ai_backend"] == "mock"
    assert body["dependencies"]["ollama"]["status"] == "unavailable"


def test_ai_on_with_registered_backend_succeeds(client, monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    monkeypatch.setenv("OOBIR_LLM_BACKEND", "mock")
    backend = FakeBackend("mock", "positive sentiment")
    llm_backends.register_backend(backend)

    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch("flow.get_news", return_value=[{"content": {"summary": "Good news"}}]),
    ):
        response = client.get("/api/ai/news-sentiment/AAPL")

    assert response.status_code == 200
    assert response.json() == "positive sentiment"
    assert len(backend.calls) == 1


def test_ai_on_without_backend_returns_503(client, monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    monkeypatch.setenv("OOBIR_LLM_BACKEND", "openai_compatible")

    with patch("flow.get_fundamentals") as fundamentals:
        response = client.get("/api/ai/fundamental-analysis/AAPL")

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "not configured" in detail
    assert "OOBIR_LLM_BASE_URL" in detail
    fundamentals.assert_not_called()


def test_registered_ollama_backend_is_not_replaced(client, monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    backend = FakeBackend("ollama", "mocked ollama reply")
    llm_backends.register_backend(backend)

    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch("flow.get_news", return_value=[{"content": {"summary": "News"}}]),
    ):
        response = client.get("/api/ai/news-sentiment/AAPL")

    assert response.status_code == 200
    assert response.json() == "mocked ollama reply"
    assert len(backend.calls) == 1


def test_ai_on_backend_failure_returns_503(client, monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    monkeypatch.setenv("OOBIR_LLM_BACKEND", "mock")
    llm_backends.register_backend(FakeBackend("mock", error=RuntimeError("boom")))

    with (
        patch("db.get_cached_data", return_value=None),
        patch("db.set_cached_data"),
        patch("flow.get_news", return_value=[{"content": {"summary": "News"}}]),
    ):
        response = client.get("/api/ai/news-sentiment/AAPL")

    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"].lower()


def test_news_sentiment_timeout_does_not_wait_for_stuck_worker(client, monkeypatch):
    """A stuck LLM call must not hold the request open after the 504.

    The route runs the blocking backend call in a worker thread so it can time
    out. Leaving the ThreadPoolExecutor context manager calls ``shutdown()``
    with ``wait=True``, which used to wait for that stuck worker before the 504
    could reach the client, making the timeout ineffective.
    """
    import threading
    import time

    import routers.ai as ai_router

    release = threading.Event()

    def stuck(*_args, **_kwargs):
        release.wait(3)
        return "too late"

    monkeypatch.setattr(ai_router, "AI_NEWS_SENTIMENT_TIMEOUT_SECONDS", 0.05)
    started = time.monotonic()
    with patch("flow_api.with_ai_cache", side_effect=stuck):
        try:
            response = client.get("/api/ai/news-sentiment/AAPL")
        finally:
            release.set()
    elapsed = time.monotonic() - started

    assert response.status_code == 504
    assert elapsed < 1.0


def test_openai_compatible_backend_reads_env_and_returns_content(monkeypatch):
    monkeypatch.setenv("OOBIR_LLM_BASE_URL", "https://llm.example.test/v1")
    monkeypatch.setenv("OOBIR_LLM_MODEL", "hosted-model")
    monkeypatch.setenv("OOBIR_LLM_API_KEY", "test-secret-key")

    backend = llm_backends.register_openai_compatible_backend_from_env()
    response = MagicMock()
    response.json.return_value = {"choices": [{"message": {"content": "hosted reply"}}]}

    with patch("llm_backends.requests.post", return_value=response) as post:
        result = backend.chat(model="ignored", messages=[{"role": "user"}])

    assert result.message.content == "hosted reply"
    _, kwargs = post.call_args
    assert kwargs["json"]["model"] == "hosted-model"
    assert kwargs["headers"]["Authorization"] == "Bearer test-secret-key"


def test_openai_compatible_backend_accepts_openai_key_fallback(monkeypatch):
    monkeypatch.setenv("OOBIR_LLM_BASE_URL", "https://llm.example.test/v1")
    monkeypatch.setenv("OOBIR_LLM_MODEL", "hosted-model")
    monkeypatch.setenv("OPENAI_API_KEY", "fallback-key")

    backend = llm_backends.register_openai_compatible_backend_from_env()

    assert backend.model == "hosted-model"


def test_openai_compatible_backend_errors_do_not_leak_keys(monkeypatch):
    backend = llm_backends.OpenAICompatibleBackend(
        "https://llm.example.test/v1", "hosted-model", "never-log-me"
    )
    response = MagicMock()
    response.raise_for_status.side_effect = RuntimeError("provider rejected request")

    with (
        patch("llm_backends.requests.post", return_value=response),
        pytest.raises(RuntimeError) as exc_info,
    ):
        backend.chat(messages=[])

    assert "never-log-me" not in str(exc_info.value)


def test_openai_compatible_missing_env_is_clear_and_has_no_secret(monkeypatch):
    monkeypatch.setenv("OOBIR_LLM_API_KEY", "never-log-me")

    with pytest.raises(ValueError) as exc_info:
        llm_backends.register_openai_compatible_backend_from_env()

    message = str(exc_info.value)
    assert "OOBIR_LLM_BASE_URL" in message
    assert "OOBIR_LLM_MODEL" in message
    assert "never-log-me" not in message


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", " True "])
def test_ai_enabled_accepts_true_values(monkeypatch, raw):
    monkeypatch.setenv("OOBIR_AI_ENABLED", raw)
    assert llm_backends.ai_enabled() is True


@pytest.mark.parametrize("raw", ["0", "false", "FALSE", "", "yes"])
def test_ai_enabled_rejects_other_values(monkeypatch, raw):
    monkeypatch.setenv("OOBIR_AI_ENABLED", raw)
    assert llm_backends.ai_enabled() is False


def test_ensure_ai_backend_disabled_raises():
    with pytest.raises(flow.AIUnavailableError) as exc_info:
        flow.ensure_ai_backend()
    assert "disabled" in str(exc_info.value).lower()


def test_ensure_ai_backend_uses_legacy_ollama_callable(monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")

    def fake_chat(**kwargs):
        return kwargs

    with (
        patch.object(flow, "ensure_ollama"),
        patch.object(flow, "_CHAT", fake_chat),
    ):
        backend = flow.ensure_ai_backend()

    assert backend.name == "ollama"
    assert backend.chat(model="m") == {"model": "m"}


def test_ensure_ai_backend_gemini_is_not_built_in(monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")
    monkeypatch.setenv("OOBIR_LLM_BACKEND", "gemini")

    with pytest.raises(flow.AIUnavailableError) as exc_info:
        flow.ensure_ai_backend()

    assert "openai_compatible" in str(exc_info.value)


def test_ai_backend_error_reports_ollama_when_missing(monkeypatch):
    monkeypatch.setenv("OOBIR_AI_ENABLED", "true")

    assert "ollama" in flow.ai_backend_error()
