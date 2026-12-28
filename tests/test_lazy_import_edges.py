"""Edge-case tests for :mod:`lazy_import` (issue #462).

Covers missing modules, repeated attribute access and caching, attribute
errors, and error-message propagation for :class:`lazy_import.LazyModule`.
Every test monkeypatches ``lazy_import.importlib.import_module`` so the suite
stays fully offline and deterministic.
"""

from __future__ import annotations

import types

import pytest

import lazy_import


def _module(name: str, **attrs: object) -> types.ModuleType:
    mod = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    return mod


class TestMissingModules:
    """Reads against a module that cannot be imported raise promptly."""

    def test_read_raises_module_not_found_with_module_name(self, monkeypatch):
        def failing(name: str):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)

        monkeypatch.setattr(lazy_import.importlib, "import_module", failing)
        proxy = lazy_import.LazyModule("definitely_absent_pkg")

        with pytest.raises(ModuleNotFoundError) as excinfo:
            _ = proxy.ANY_ATTRIBUTE

        assert "definitely_absent_pkg" in str(excinfo.value)

    def test_read_failure_is_not_cached_and_raises_again(self, monkeypatch):
        attempts: list[str] = []

        def always_missing(name: str):
            attempts.append(name)
            raise ModuleNotFoundError(f"No module named {name!r}")

        monkeypatch.setattr(lazy_import.importlib, "import_module", always_missing)
        proxy = lazy_import.LazyModule("absent_pkg")

        for _ in range(3):
            with pytest.raises(ModuleNotFoundError):
                _ = proxy.ATTR

        assert attempts == ["absent_pkg"] * 3

    def test_resolve_on_missing_module_propagates(self, monkeypatch):
        def failing(name: str):
            raise ImportError(f"cannot import {name!r} offline")

        monkeypatch.setattr(lazy_import.importlib, "import_module", failing)
        proxy = lazy_import.LazyModule("broken_pkg")

        with pytest.raises(ImportError, match="cannot import 'broken_pkg' offline"):
            proxy._resolve()

    def test_repr_of_missing_module_stays_safe(self, monkeypatch):
        def failing(name: str):
            raise ModuleNotFoundError(f"No module named {name!r}")

        monkeypatch.setattr(lazy_import.importlib, "import_module", failing)
        proxy = lazy_import.LazyModule("absent_pkg")

        assert repr(proxy) == "<lazy module 'absent_pkg'>"


class TestRepeatedAccessAndCaching:
    """The wrapped module is imported exactly once and then reused."""

    def test_many_reads_import_only_once(self, monkeypatch):
        module = _module("cached_pkg", VALUE="stable")
        calls: list[str] = []

        def fake_import(name: str):
            calls.append(name)
            return module

        monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import)
        proxy = lazy_import.LazyModule("cached_pkg")

        for _ in range(5):
            assert proxy.VALUE == "stable"
        for _ in range(5):
            assert proxy._resolve() is module

        assert calls == ["cached_pkg"]

    def test_seeded_cache_prevents_import_entirely(self, monkeypatch):
        def failing(name: str):
            raise AssertionError(f"import attempted for {name!r}")

        monkeypatch.setattr(lazy_import.importlib, "import_module", failing)
        module = _module("seeded_pkg", VALUE="seeded")
        proxy = lazy_import.LazyModule("seeded_pkg")
        proxy._module = module

        assert proxy.VALUE == "seeded"
        assert proxy._resolve() is module

    def test_writes_then_reads_keep_single_import(self, monkeypatch):
        module = _module("mixed_pkg")
        calls: list[str] = []

        def fake_import(name: str):
            calls.append(name)
            return module

        monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import)
        proxy = lazy_import.LazyModule("mixed_pkg")

        proxy.NEW_ATTR = 1
        assert proxy.NEW_ATTR == 1
        assert proxy.NEW_ATTR == 1
        assert module.NEW_ATTR == 1

        assert calls == ["mixed_pkg"]

    def test_reassignment_after_resolution_updates_real_module(self, monkeypatch):
        module = _module("reassign_pkg", VALUE="first")

        def fake_import(name: str):
            return module

        monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import)
        proxy = lazy_import.LazyModule("reassign_pkg")

        assert proxy.VALUE == "first"
        proxy.VALUE = "second"

        assert proxy.VALUE == "second"
        assert module.VALUE == "second"


class TestAttributeErrors:
    """Unknown attributes surface as AttributeError without side effects."""

    def test_missing_attribute_raises_attribute_error(self, monkeypatch):
        module = _module("attrs_pkg", PRESENT="yes")
        monkeypatch.setattr(lazy_import.importlib, "import_module", lambda name: module)
        proxy = lazy_import.LazyModule("attrs_pkg")

        with pytest.raises(AttributeError, match="MISSING_ATTR"):
            _ = proxy.MISSING_ATTR

    def test_attribute_error_message_names_the_attribute(self, monkeypatch):
        module = _module("attrs_pkg")

        def fake_import(name: str):
            return module

        monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import)
        proxy = lazy_import.LazyModule("attrs_pkg")

        with pytest.raises(AttributeError) as excinfo:
            _ = proxy.NOT_DEFINED_HERE

        assert "NOT_DEFINED_HERE" in str(excinfo.value)

    def test_attribute_error_after_cache_is_still_raised(self, monkeypatch):
        module = _module("attrs_pkg", PRESENT="yes")
        monkeypatch.setattr(lazy_import.importlib, "import_module", lambda name: module)
        proxy = lazy_import.LazyModule("attrs_pkg")

        assert proxy.PRESENT == "yes"

        with pytest.raises(AttributeError, match="ALSO_MISSING"):
            _ = proxy.ALSO_MISSING

    def test_dunder_lookup_falls_through_to_import(self, monkeypatch):
        """Non-slot dunder reads go through __getattr__ like normal names."""
        module = _module("dunder_pkg")
        calls: list[str] = []

        def fake_import(name: str):
            calls.append(name)
            return module

        monkeypatch.setattr(lazy_import.importlib, "import_module", fake_import)
        proxy = lazy_import.LazyModule("dunder_pkg")

        with pytest.raises(AttributeError):
            _ = proxy.__some_unknown_dunder__

        assert calls == ["dunder_pkg"]


class TestErrorMessages:
    """Import failures propagate with their original messages intact."""

    def test_import_error_message_is_preserved_verbatim(self, monkeypatch):
        message = "pandas 3.0 requires numpy>=2 (offline stub)"

        def failing(name: str):
            raise ImportError(message)

        monkeypatch.setattr(lazy_import.importlib, "import_module", failing)
        proxy = lazy_import.LazyModule("versioned_pkg")

        with pytest.raises(ImportError) as excinfo:
            _ = proxy.DATAFRAME

        assert str(excinfo.value) == message

    def test_non_import_exception_from_importlib_propagates(self, monkeypatch):
        def failing(name: str):
            raise RuntimeError(f"hook exploded for {name!r}")

        monkeypatch.setattr(lazy_import.importlib, "import_module", failing)
        proxy = lazy_import.LazyModule("hooked_pkg")

        with pytest.raises(RuntimeError, match="hook exploded for 'hooked_pkg'"):
            _ = proxy.ATTR

    def test_missing_module_error_on_assignment_keeps_module_name(self, monkeypatch):
        def failing(name: str):
            raise ModuleNotFoundError(f"No module named {name!r}")

        monkeypatch.setattr(lazy_import.importlib, "import_module", failing)
        proxy = lazy_import.LazyModule("absent_for_write")

        with pytest.raises(ModuleNotFoundError, match="absent_for_write"):
            proxy.ATTR = "value"

    def test_error_after_partial_cache_still_reports_original(self, monkeypatch):
        module = _module("partial_pkg")
        calls: list[str] = []

        def flaky(name: str):
            calls.append(name)
            if len(calls) == 1:
                raise ImportError("first attempt fails offline")
            return module

        monkeypatch.setattr(lazy_import.importlib, "import_module", flaky)
        proxy = lazy_import.LazyModule("partial_pkg")

        with pytest.raises(ImportError, match="first attempt fails offline"):
            _ = proxy.RECOVERED

        assert proxy._resolve() is module
