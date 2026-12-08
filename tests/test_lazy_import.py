"""Offline unit tests for the :mod:`lazy_import` proxy.

``flow`` and ``flow_api`` wrap pandas/numpy in :class:`LazyModule` so importing
the API does not pull heavy libraries into idle workers. These tests exercise
the proxy directly with fake modules, so they never import pandas/numpy and
stay deterministic.
"""

from __future__ import annotations

import types

import pytest

import lazy_import


def _fake_module(name: str, **attributes: object) -> types.ModuleType:
    module = types.ModuleType(name)
    for attribute, value in attributes.items():
        setattr(module, attribute, value)
    return module


def test_repr_does_not_import_the_wrapped_module(monkeypatch):
    import_calls: list[str] = []

    def fail_import(name: str):
        import_calls.append(name)
        raise AssertionError(f"repr imported {name!r}")

    monkeypatch.setattr(lazy_import.importlib, "import_module", fail_import)

    proxy = lazy_import.LazyModule("not_imported_for_repr")

    assert repr(proxy) == "<lazy module 'not_imported_for_repr'>"
    assert import_calls == []


def test_attribute_access_imports_once_and_caches_the_module(monkeypatch):
    module = _fake_module("fake_lazy_module", MARKER="from-fake-module")
    import_calls: list[str] = []

    def fake_import(name: str):
        import_calls.append(name)
        return module

    monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import)

    proxy = lazy_import.LazyModule("fake_lazy_module")

    assert proxy.MARKER == "from-fake-module"
    assert proxy.MARKER == "from-fake-module"
    assert import_calls == ["fake_lazy_module"]
    assert proxy._resolve() is module
    assert import_calls == ["fake_lazy_module"]


def test_missing_attribute_raises_attribute_error(monkeypatch):
    module = _fake_module("fake_lazy_module")

    monkeypatch.setattr(lazy_import.importlib, "import_module", lambda name: module)

    proxy = lazy_import.LazyModule("fake_lazy_module")

    with pytest.raises(AttributeError, match="not_a_real_attribute"):
        _ = proxy.not_a_real_attribute


def test_attribute_assignment_imports_and_writes_through(monkeypatch):
    module = _fake_module("fake_lazy_module", VALUE="original")
    import_calls: list[str] = []

    def fake_import(name: str):
        import_calls.append(name)
        return module

    monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import)

    proxy = lazy_import.LazyModule("fake_lazy_module")
    proxy.VALUE = "patched"

    assert proxy.VALUE == "patched"
    assert module.VALUE == "patched"
    assert import_calls == ["fake_lazy_module"]


def test_failed_import_is_retried_on_the_next_access(monkeypatch):
    module = _fake_module("fake_lazy_module", MARKER="available")
    import_calls: list[str] = []

    def flaky_import(name: str):
        import_calls.append(name)
        if len(import_calls) == 1:
            raise ImportError("temporarily unavailable")
        return module

    monkeypatch.setattr(lazy_import.importlib, "import_module", flaky_import)

    proxy = lazy_import.LazyModule("fake_lazy_module")

    with pytest.raises(ImportError, match="temporarily unavailable"):
        _ = proxy.MARKER

    assert proxy.MARKER == "available"
    assert import_calls == ["fake_lazy_module", "fake_lazy_module"]
