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

import threading
from typing import Any

_LOCK = threading.RLock()
_BACKENDS: dict[str, Any] = {}
_DEFAULT: str | None = None


class ChatBackend:
    """Base class for LLM chat backends."""

    name = ""

    def chat(self, **kwargs: Any) -> Any:
        """Send a chat request and return the provider response."""
        raise NotImplementedError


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
