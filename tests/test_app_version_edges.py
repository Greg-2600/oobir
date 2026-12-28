"""Edge-case tests for app_version.py version sources and their fallbacks.

Covers missing, blank, whitespace, and malformed ``OOBIR_GIT_SHA`` sources
both through the live process environment (via ``monkeypatch``) and through
explicit mappings, plus a file-backed source staged under ``tmp_path``. The
module under test has no other inputs, so the fallback for every bad source
is ``UNKNOWN_COMMIT`` and ``version_payload`` must always report the product
version unchanged. Tests are deterministic and fully offline.
"""

from __future__ import annotations

import app_version

UNKNOWN = app_version.UNKNOWN_COMMIT
SHA_ENV = app_version.GIT_SHA_ENV


def test_missing_variable_in_process_environment_falls_back(monkeypatch):
    """A completely absent source reports unknown for both helpers."""
    monkeypatch.delenv(SHA_ENV, raising=False)
    assert app_version.git_commit() == UNKNOWN
    assert app_version.git_commit(None) == UNKNOWN
    assert app_version.version_payload() == {
        "version": app_version.APP_VERSION,
        "commit": UNKNOWN,
    }


def test_missing_variable_in_explicit_mapping_falls_back():
    """An empty mapping without the key behaves like a missing variable."""
    assert app_version.git_commit({}) == UNKNOWN
    assert app_version.version_payload({})["commit"] == UNKNOWN


def test_blank_variable_falls_back(monkeypatch):
    """An empty-string source is blank and never echoed."""
    monkeypatch.setenv(SHA_ENV, "")
    assert app_version.git_commit() == UNKNOWN
    assert app_version.version_payload()["commit"] == UNKNOWN


def test_whitespace_only_variable_falls_back(monkeypatch):
    """Whitespace-only sources strip down to nothing and fall back."""
    for raw in [" ", "\t", "\n", "   \t\n  ", "\r\n"]:
        monkeypatch.setenv(SHA_ENV, raw)
        assert app_version.git_commit() == UNKNOWN, repr(raw)
        assert app_version.version_payload()["commit"] == UNKNOWN, repr(raw)


def test_blank_and_whitespace_sources_fall_back_in_explicit_mappings():
    """Explicit mappings follow the same fallback without touching env."""
    for raw in ["", " ", "\t\n"]:
        assert app_version.git_commit({SHA_ENV: raw}) == UNKNOWN, repr(raw)
    assert app_version.version_payload({SHA_ENV: "   "}) == {
        "version": app_version.APP_VERSION,
        "commit": UNKNOWN,
    }


def test_malformed_variable_falls_back(monkeypatch):
    """Malformed tokens must not be echoed by the version helpers."""
    malformed = [
        "not a sha",
        "../etc/passwd",
        "abc;rm -rf /",
        "abc$(whoami)",
        "abc|def",
        "sha\nwith\nnewlines",
        "1.2.3\n4.5.6",
        "dead" + "beef" * 30,  # 64 chars is fine; longer is not
        "éabc123",  # non-ASCII
        "abc def",
        "abc/def",
    ]
    for raw in malformed:
        monkeypatch.setenv(SHA_ENV, raw)
        assert app_version.git_commit() == UNKNOWN, repr(raw)
        assert app_version.version_payload()["commit"] == UNKNOWN, repr(raw)


def test_overlong_token_falls_back_at_length_boundary(monkeypatch):
    """Exactly 64 characters is accepted; one more falls back."""
    monkeypatch.setenv(SHA_ENV, "a" * 64)
    assert app_version.git_commit() == "a" * 64
    monkeypatch.setenv(SHA_ENV, "a" * 65)
    assert app_version.git_commit() == UNKNOWN
    assert app_version.version_payload()["commit"] == UNKNOWN


def test_padded_valid_token_is_stripped_and_accepted(monkeypatch):
    """Surrounding whitespace around a safe token is trimmed, not fatal."""
    monkeypatch.setenv(SHA_ENV, "  deadbee  ")
    assert app_version.git_commit() == "deadbee"
    assert app_version.version_payload()["commit"] == "deadbee"
    monkeypatch.setenv(SHA_ENV, "\t" + "v1.2.3-4-gabcdef0" + "\n")
    assert app_version.git_commit() == "v1.2.3-4-gabcdef0"


def test_safe_token_alphabet_is_accepted(monkeypatch):
    """Dots, underscores, and dashes are part of the allowed token set."""
    for raw in ["abc.def", "abc_def", "abc-def", "v1.0.0-12-gabcdef0"]:
        monkeypatch.setenv(SHA_ENV, raw)
        assert app_version.git_commit() == raw, repr(raw)


def test_file_backed_source_with_malformed_content_falls_back(tmp_path, monkeypatch):
    """A source staged as a file still falls back when its content is bad."""
    sha_file = tmp_path / "OOBIR_GIT_SHA"
    sha_file.write_text("not a sha\n", encoding="utf-8")
    monkeypatch.setenv(SHA_ENV, sha_file.read_text(encoding="utf-8").strip())
    assert app_version.git_commit() == UNKNOWN

    sha_file.write_text("cafe123\n", encoding="utf-8")
    monkeypatch.setenv(SHA_ENV, sha_file.read_text(encoding="utf-8").strip())
    assert app_version.git_commit() == "cafe123"


def test_payload_shape_is_stable_for_every_bad_source(monkeypatch):
    """The payload always has exactly version and commit keys."""
    for raw in [None, "", "   ", "bad sha"]:
        if raw is None:
            monkeypatch.delenv(SHA_ENV, raising=False)
        else:
            monkeypatch.setenv(SHA_ENV, raw)
        payload = app_version.version_payload()
        assert set(payload) == {"version", "commit"}
        assert payload["version"] == app_version.APP_VERSION
        assert payload["commit"] == UNKNOWN
