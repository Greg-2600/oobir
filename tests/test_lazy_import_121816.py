"""Offline unit tests for :mod:`lazy_import` covering lazy load, caching, and missing module errors.

Requested by task: add offline tests for lazy_import.py (lazy load, caching, missing module error) in a new tests/test_lazy_import_121816.py.
"""

from __future__ import annotations

import pytest

import lazy_import


def test_lazy_import_lazy_load_and_caching(monkeypatch):
    """Verify that LazyModule does not import the module until attribute access,
    and caches the imported module on subsequent accesses.
    """
    import_calls: list[str] = []

    class FakeModule:
        SOME_ATTR = "hello"

    def fake_import_module(name: str):
        import_calls.append(name)
        return FakeModule()

    monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import_module)

    proxy = lazy_import.LazyModule("nonexistent_yet")

    # Before attribute access, import_module should not have been called.
    assert import_calls == []

    # First attribute access triggers import.
    assert proxy.SOME_ATTR == "hello"
    assert import_calls == ["nonexistent_yet"]

    # Subsequent attribute access uses cached module without re-importing.
    assert proxy.SOME_ATTR == "hello"
    assert import_calls == ["nonexistent_yet"]


def test_lazy_import_missing_module_error(monkeypatch):
    """Verify that attempting to resolve or access an attribute on a non-existent
    module correctly raises ModuleNotFoundError (or ImportError / whatever importlib raises).
    """

    def failing_import_module(name: str):
        raise ModuleNotFoundError(f"No module named '{name}'")

    monkeypatch.setattr(lazy_import.importlib, "import_module", failing_import_module)

    proxy = lazy_import.LazyModule("completely_missing_module")

    with pytest.raises(
        ModuleNotFoundError, match="No module named 'completely_missing_module'"
    ):
        _ = proxy.some_attribute
