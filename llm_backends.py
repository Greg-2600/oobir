"""Pluggable LLM chat backends for the analysis helpers in ``flow.py``.

Ollama remains the default backend. This module adds a small registry so a
deployment can supply another local or hosted client without editing every
analysis function. Backends are ordinary objects with a ``name`` and a
``chat(**kwargs)`` method that accepts the same keyword arguments as
``ollama.chat``.

Example:
    >>> import llm_backends
    >>> llm_backends.register_backend(MyBackend(), default=True)
    >>> llm_backends.chat(model="local", messages=[])
"""

from __future__ import annotations

import os
import threading
from types import SimpleNamespace
from typing import Any

from lazy_import import LazyModule

# Only the hosted backend needs the HTTP client. Keep it out of the import path
# for deployments that use the default local Ollama backend or disable AI.
requests = LazyModule("requests")

_LOCK = threading.RLock()
_BACKENDS: dict[str, Any] = {}
_DEFAULT: str | None = None

DEFAULT_BACKEND_NAME = "ollama"
AI_DISABLED_DETAIL = "AI analysis is disabled. Set OOBIR_AI_ENABLED=true to enable it."


def _env_flag(name: str) -> bool:
    """Return True only when an environment flag is ``1`` or ``true``."""
    raw = os.getenv(name)
    if raw is None:
        return False
    return raw.strip().lower() in ("1", "true")


def ai_enabled() -> bool:
    """Return whether AI analysis is enabled for this process."""
    return _env_flag("OOBIR_AI_ENABLED")


def selected_backend_name() -> str:
    """Return the configured backend name, defaulting to Ollama."""
    name = os.getenv("OOBIR_LLM_BACKEND")
    if name and name.strip():
        return name.strip().lower()
    return DEFAULT_BACKEND_NAME


class ChatBackend:
    """Base class for LLM chat backends."""

    name = ""

    def chat(self, **kwargs: Any) -> Any:
        """Send a chat request and return the provider response."""
        raise NotImplementedError


class OpenAICompatibleBackend(ChatBackend):
    """Chat backend for an OpenAI-compatible ``/chat/completions`` endpoint."""

    name = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        timeout: float = 60,
    ):
        if not base_url or not base_url.strip():
            raise ValueError("base_url must not be empty")
        if not model or not model.strip():
            raise ValueError("model must not be empty")
        if not api_key or not api_key.strip():
            raise ValueError("api_key must not be empty")
        self.base_url = base_url.strip()
        self.model = model.strip()
        self._api_key = api_key.strip()
        self.timeout = timeout

    def _chat_url(self) -> str:
        url = self.base_url.rstrip("/")
        if url.endswith("/chat/completions"):
            return url
        return f"{url}/chat/completions"

    def chat(self, **kwargs: Any) -> Any:
        """Call the hosted endpoint and return an Ollama-shaped response."""
        payload = {
            "model": self.model,
            "messages": kwargs.get("messages", []),
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        try:
            response = requests.post(
                self._chat_url(),
                json=payload,
                headers=headers,
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except Exception as exc:  # pylint: disable=broad-except
            # Never include request headers or response bodies here: they can
            # contain credentials or provider-specific sensitive details.
            raise RuntimeError("OpenAI-compatible backend request failed") from exc
        return SimpleNamespace(message=SimpleNamespace(content=content))


def openai_compatible_config_from_env() -> tuple[str, str, str, list[str]]:
    """Read hosted backend settings and list any missing required variables."""
    base_url = (os.getenv("OOBIR_LLM_BASE_URL") or "").strip()
    model = (os.getenv("OOBIR_LLM_MODEL") or "").strip()
    api_key = (
        os.getenv("OOBIR_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
    ).strip()

    missing = []
    if not base_url:
        missing.append("OOBIR_LLM_BASE_URL")
    if not model:
        missing.append("OOBIR_LLM_MODEL")
    if not api_key:
        missing.append("OOBIR_LLM_API_KEY or OPENAI_API_KEY")
    return base_url, model, api_key, missing


def register_openai_compatible_backend_from_env(
    *, replace: bool = True
) -> OpenAICompatibleBackend:
    """Register the hosted backend from environment settings."""
    base_url, model, api_key, missing = openai_compatible_config_from_env()
    if missing:
        raise ValueError("missing " + ", ".join(missing))
    backend = OpenAICompatibleBackend(base_url, model, api_key)
    register_backend(backend, default=True, replace=replace)
    return backend


class CallableChatBackend(ChatBackend):
    """Wrap a callable (such as ``ollama.chat``) as a named backend."""

    def __init__(self, name: str, chat: Any):
        if not name or not name.strip():
            raise ValueError("backend name must not be empty")
        if not callable(chat):
            raise TypeError("chat must be callable")
        self.name = name
        self._chat = chat

    def chat(self, **kwargs: Any) -> Any:
        return self._chat(**kwargs)


def _validate_backend(backend: Any) -> None:
    name = getattr(backend, "name", None)
    if not isinstance(name, str) or not name.strip():
        raise ValueError("backend name must not be empty")
    if not callable(getattr(backend, "chat", None)):
        raise TypeError("backend chat must be callable")


def register_backend(
    backend: Any,
    *,
    default: bool = False,
    replace: bool = False,
) -> Any:
    """Register a chat backend and optionally make it the default.

    Args:
        backend: Object with a non-empty ``name`` and a callable ``chat``.
        default: Make this backend the default when ``name`` is omitted.
        replace: Replace an existing backend with the same name instead of
            raising ``ValueError``.

    Returns:
        The registered backend.
    """
    _validate_backend(backend)
    global _DEFAULT
    with _LOCK:
        if backend.name in _BACKENDS and not replace:
            raise ValueError(f"backend already registered: {backend.name}")
        _BACKENDS[backend.name] = backend
        if default or _DEFAULT is None:
            _DEFAULT = backend.name
    return backend


def unregister_backend(name: str) -> bool:
    """Remove a backend by name and return whether it was registered."""
    global _DEFAULT
    with _LOCK:
        if name not in _BACKENDS:
            return False
        del _BACKENDS[name]
        if _DEFAULT == name:
            _DEFAULT = next(iter(_BACKENDS), None)
        return True


def available_backends() -> tuple[str, ...]:
    """Return the registered backend names in registration order."""
    with _LOCK:
        return tuple(_BACKENDS)


def get_backend(name: str | None = None) -> Any | None:
    """Return a backend by name, or the default backend when name is omitted."""
    with _LOCK:
        key = name if name is not None else _DEFAULT
        if key is None:
            return None
        return _BACKENDS.get(key)


def set_default_backend(name: str) -> Any:
    """Make an already registered backend the default."""
    global _DEFAULT
    with _LOCK:
        if name not in _BACKENDS:
            raise ValueError(f"unknown backend: {name}")
        _DEFAULT = name
        return _BACKENDS[name]


def chat(name: str | None = None, **kwargs: Any) -> Any:
    """Send a chat request to a named backend or the default backend."""
    backend = get_backend(name)
    if backend is None:
        raise RuntimeError("no LLM backend is registered")
    return backend.chat(**kwargs)
