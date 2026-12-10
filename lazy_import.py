"""Helpers for importing heavy modules only when they are actually used.

The API imports :mod:`flow` and :mod:`flow_api` at startup, but most requests
serve cached JSON or health checks and never touch pandas or numpy. Those
libraries add tens of megabytes to every worker process, so keep the familiar
``module.attribute`` syntax while deferring the real import to first access.
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any


class LazyModule:
    """Proxy that imports a module the first time an attribute is read."""

    __slots__ = ("_module", "_name")

    def __init__(self, name: str) -> None:
        self._name = name
        self._module: ModuleType | None = None

    def _resolve(self) -> ModuleType:
        """Import and cache the wrapped module."""
        if self._module is None:
            self._module = importlib.import_module(self._name)
        return self._module

    def __getattr__(self, attribute: str) -> Any:
        """Forward attribute access, importing the module on first use."""
        return getattr(self._resolve(), attribute)

    def __setattr__(self, attribute: str, value: Any) -> None:
        """Forward assignment so test doubles can patch the real module.

        ``unittest.mock.patch`` restores a replaced attribute with ``setattr``
        on the object it patched. Delegating writes keeps ``module.attr``
        patches working when ``module`` is a lazy proxy.
        """
        if attribute in self.__slots__:
            object.__setattr__(self, attribute, value)
            return
        setattr(self._resolve(), attribute, value)

    def __repr__(self) -> str:
        """Represent the proxy without importing the wrapped module."""
        return f"<lazy module {self._name!r}>"
