"""Deterministic offline pytest tests for runtime_env edge cases.

Covers unset, blank, whitespace, malformed, and boundary environment values and
their defaults, using monkeypatch only.
"""

from __future__ import annotations

import pytest

import runtime_env


class TestRuntimeEnvEdgesUnsetAndDefaults:
    def test_environment_name_unset_defaults_to_development(self, monkeypatch):
        monkeypatch.delenv("OOBIR_ENV", raising=False)
        assert runtime_env.environment_name() == "development"
        assert runtime_env.is_production() is False

    def test_resolve_api_keys_unset_uses_development_fallback(self, monkeypatch):
        monkeypatch.delenv("OOBIR_ENV", raising=False)
        monkeypatch.delenv("OOBIR_API_KEYS", raising=False)
        assert runtime_env.resolve_api_keys(None, None) == {
            runtime_env.DEV_API_KEY_FALLBACK
        }

    def test_resolve_pg_password_unset_uses_development_fallback(self, monkeypatch):
        monkeypatch.delenv("OOBIR_ENV", raising=False)
        monkeypatch.delenv("PGPASSWORD", raising=False)
        assert (
            runtime_env.resolve_pg_password(None) == runtime_env.DEV_PGPASSWORD_FALLBACK
        )


class TestRuntimeEnvEdgesBlankAndWhitespace:
    @pytest.mark.parametrize("blank_val", ["", "   ", "\t", "\n", " \t \n "])
    def test_environment_name_blank_or_whitespace_defaults_to_development(
        self, monkeypatch, blank_val
    ):
        monkeypatch.setenv("OOBIR_ENV", blank_val)
        assert runtime_env.environment_name() == "development"
        assert runtime_env.is_production() is False

    @pytest.mark.parametrize("blank_val", ["", "   ", "\t", "\n", " , , ", "  ,  "])
    def test_resolve_api_keys_blank_or_whitespace_development(
        self, monkeypatch, blank_val
    ):
        monkeypatch.setenv("OOBIR_ENV", "development")
        monkeypatch.setenv("OOBIR_API_KEYS", blank_val)
        assert runtime_env.resolve_api_keys(None, None) == {
            runtime_env.DEV_API_KEY_FALLBACK
        }

    @pytest.mark.parametrize("blank_val", ["", "   ", "\t", "\n"])
    def test_resolve_pg_password_blank_or_whitespace_development(
        self, monkeypatch, blank_val
    ):
        monkeypatch.setenv("OOBIR_ENV", "development")
        monkeypatch.setenv("PGPASSWORD", blank_val)
        assert (
            runtime_env.resolve_pg_password(None) == runtime_env.DEV_PGPASSWORD_FALLBACK
        )


class TestRuntimeEnvEdgesMalformedAndBoundaries:
    @pytest.mark.parametrize(
        "malformed_env",
        [
            "PROD",
            "Production",
            "PRODUCTION ",
            "prod\t",
            "INVALID",
            "prod-staging",
            "production123",
            "0",
            "false",
            "None",
        ],
    )
    def test_environment_name_malformed_or_boundary_values(
        self, monkeypatch, malformed_env
    ):
        monkeypatch.setenv("OOBIR_ENV", malformed_env)
        normalized = runtime_env.environment_name()
        # Only strict "production" or "prod" (case-insensitive, trimmed) should count as production
        expected_is_prod = (
            malformed_env.strip().lower() in runtime_env.PRODUCTION_ENV_NAMES
        )
        assert runtime_env.is_production() == expected_is_prod
        if not expected_is_prod:
            assert (
                normalized != "production"
                or malformed_env.strip().lower() == "production"
            )

    @pytest.mark.parametrize(
        "api_keys_input",
        [
            "key1,,key2",
            "  key1  , , key2  ,",
            ",,key1,,",
            "key1,key2,key1",  # duplicate keys should deduplicate in set
        ],
    )
    def test_resolve_api_keys_malformed_delimiters_and_duplicates(
        self, monkeypatch, api_keys_input
    ):
        monkeypatch.setenv("OOBIR_ENV", "development")
        monkeypatch.setenv("OOBIR_API_KEYS", api_keys_input)
        resolved = runtime_env.resolve_api_keys(None, None)
        assert "key1" in resolved
        assert "key2" in resolved or len(resolved) == 1

    def test_production_fails_closed_on_malformed_or_missing_credentials(
        self, monkeypatch
    ):
        monkeypatch.setenv("OOBIR_ENV", "production")

        # Unset / blank api keys raise RuntimeError
        monkeypatch.delenv("OOBIR_API_KEYS", raising=False)
        with pytest.raises(RuntimeError, match="OOBIR_API_KEYS"):
            runtime_env.resolve_api_keys(None, None)

        monkeypatch.setenv("OOBIR_API_KEYS", "   , , ")
        with pytest.raises(RuntimeError, match="OOBIR_API_KEYS"):
            runtime_env.resolve_api_keys(None, None)

        # Unset / blank password raise RuntimeError
        monkeypatch.delenv("PGPASSWORD", raising=False)
        with pytest.raises(RuntimeError, match="PGPASSWORD"):
            runtime_env.resolve_pg_password(None)

        monkeypatch.setenv("PGPASSWORD", "   ")
        with pytest.raises(RuntimeError, match="PGPASSWORD"):
            runtime_env.resolve_pg_password(None)
