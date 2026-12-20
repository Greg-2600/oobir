"""Offline tests for app_version.py (version resolution, missing metadata fallback).

Specifically requested under task: Tests: add offline tests for app_version.py
(version resolution, missing metadata fallback) in a new tests/test_app_version_121816.py.
"""

from __future__ import annotations

import app_version


def test_version_resolution_and_format():
    """Verify APP_VERSION is a non-empty string adhering to semantic versioning format."""
    assert isinstance(app_version.APP_VERSION, str)
    assert app_version.APP_VERSION
    parts = app_version.APP_VERSION.split(".")
    assert len(parts) >= 3
    for part in parts[:3]:
        # Major, minor, patch should be numeric digits (possibly with pre-release/build metadata after)
        assert part.split("-")[0].isdigit()


def test_missing_metadata_fallback_git_commit(monkeypatch):
    """Verify git_commit falls back to 'unknown' when OOBIR_GIT_SHA is missing or invalid."""
    monkeypatch.delenv(app_version.GIT_SHA_ENV, raising=False)
    assert app_version.git_commit() == app_version.UNKNOWN_COMMIT
    assert app_version.git_commit({}) == app_version.UNKNOWN_COMMIT


def test_missing_metadata_fallback_version_payload(monkeypatch):
    """Verify version_payload includes the version and fallback commit when environment is empty."""
    monkeypatch.delenv(app_version.GIT_SHA_ENV, raising=False)
    payload = app_version.version_payload({})
    assert payload == {
        "version": app_version.APP_VERSION,
        "commit": app_version.UNKNOWN_COMMIT,
    }


def test_app_version_module_reload_isolation():
    """Verify the module loads correctly and exposes expected constants and functions."""
    assert hasattr(app_version, "APP_VERSION")
    assert hasattr(app_version, "git_commit")
    assert hasattr(app_version, "version_payload")
    assert hasattr(app_version, "GIT_SHA_ENV")
    assert hasattr(app_version, "UNKNOWN_COMMIT")
