"""Tests for fail-closed production credential handling."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

import db_timescale
import runtime_env

ROOT = Path(__file__).resolve().parent.parent


class TestEnvironmentSwitch:
    def test_defaults_to_development(self):
        assert runtime_env.environment_name({}) == "development"
        assert runtime_env.is_production({}) is False

    @pytest.mark.parametrize("value", ["production", "prod", "PRODUCTION", " prod "])
    def test_production_names(self, value):
        assert runtime_env.is_production({"OOBIR_ENV": value}) is True

    @pytest.mark.parametrize("value", ["development", "dev", "test", "staging", ""])
    def test_non_production_names(self, value):
        assert runtime_env.is_production({"OOBIR_ENV": value}) is False


class TestApiKeys:
    def test_development_fallback(self):
        assert runtime_env.resolve_api_keys("", {}) == {
            runtime_env.DEV_API_KEY_FALLBACK
        }

    def test_development_keys_are_trimmed(self):
        assert runtime_env.resolve_api_keys(" one, two ,, three ", {}) == {
            "one",
            "two",
            "three",
        }

    def test_production_missing_keys_fail(self):
        with pytest.raises(RuntimeError, match="OOBIR_API_KEYS"):
            runtime_env.resolve_api_keys("", {"OOBIR_ENV": "production"})

    def test_production_blank_keys_fail(self):
        with pytest.raises(RuntimeError, match="OOBIR_API_KEYS"):
            runtime_env.resolve_api_keys(" , , ", {"OOBIR_ENV": "prod"})

    def test_production_keys_succeed(self):
        assert runtime_env.resolve_api_keys(
            "key-one,key-two", {"OOBIR_ENV": "production"}
        ) == {"key-one", "key-two"}


class TestPgPassword:
    def test_development_fallback(self):
        assert (
            runtime_env.resolve_pg_password({}) == runtime_env.DEV_PGPASSWORD_FALLBACK
        )

    def test_production_missing_password_fails(self):
        with pytest.raises(RuntimeError, match="PGPASSWORD"):
            runtime_env.resolve_pg_password({"OOBIR_ENV": "production"})

    def test_production_blank_password_fails(self):
        with pytest.raises(RuntimeError, match="PGPASSWORD"):
            runtime_env.resolve_pg_password({"OOBIR_ENV": "prod", "PGPASSWORD": "   "})

    def test_production_password_succeeds(self):
        assert (
            runtime_env.resolve_pg_password(
                {"OOBIR_ENV": "production", "PGPASSWORD": "s3cret"}
            )
            == "s3cret"
        )


class TestConnectionSettings:
    def test_production_missing_password_does_not_connect(self):
        env = {"OOBIR_ENV": "production", "PGHOST": "db.internal"}
        with (
            patch.dict(os.environ, env, clear=True),
            patch("db_timescale.psycopg2.connect") as mock_connect,
            pytest.raises(RuntimeError, match="PGPASSWORD"),
        ):
            db_timescale.get_conn()
        mock_connect.assert_not_called()

    def test_production_password_is_used(self):
        env = {
            "OOBIR_ENV": "production",
            "PGHOST": "db.internal",
            "PGPASSWORD": "s3cret",
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch("db_timescale.psycopg2.connect") as mock_connect,
        ):
            db_timescale.get_conn()
        assert mock_connect.call_args.kwargs["password"] == "s3cret"

    def test_development_password_fallback_is_used(self):
        env = {"PGHOST": "localhost", "PGPASSWORD": ""}
        with (
            patch.dict(os.environ, env, clear=True),
            patch("db_timescale.psycopg2.connect") as mock_connect,
        ):
            db_timescale.get_conn()
        assert (
            mock_connect.call_args.kwargs["password"]
            == runtime_env.DEV_PGPASSWORD_FALLBACK
        )


_STARTUP_SCRIPT = """
import os
import sys

_real_stderr = sys.stderr

try:
    import flow_api  # noqa: F401
except RuntimeError as exc:
    _real_stderr.write(f"{exc}\\n")
    _real_stderr.flush()
    os._exit(2)
except BaseException:
    import traceback

    traceback.print_exc(file=_real_stderr)
    _real_stderr.flush()
    os._exit(1)
os._exit(0)
"""


def _import_flow_api(env):
    child_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", str(ROOT)),
        **env,
    }
    return subprocess.run(
        [sys.executable, "-c", _STARTUP_SCRIPT],
        cwd=ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


class TestStartup:
    def test_production_startup_refuses_missing_api_keys(self):
        result = _import_flow_api({"OOBIR_ENV": "production"})
        assert result.returncode != 0
        assert "OOBIR_API_KEYS" in result.stderr

    def test_production_startup_succeeds_with_keys(self):
        result = _import_flow_api(
            {"OOBIR_ENV": "production", "OOBIR_API_KEYS": "prod-key"}
        )
        assert result.returncode == 0, result.stderr

    def test_development_startup_succeeds_without_keys(self):
        result = _import_flow_api({"OOBIR_ENV": "development"})
        assert result.returncode == 0, result.stderr


class TestProcessEnvironmentDefaults:
    """Default-to-process-environment paths, i.e. ``environ=None`` calls."""

    def test_environment_name_defaults_to_development(self, monkeypatch):
        monkeypatch.delenv("OOBIR_ENV", raising=False)
        assert runtime_env.environment_name() == "development"
        assert runtime_env.is_production() is False

    def test_environment_name_reads_process_environment(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "prod")
        assert runtime_env.environment_name() == "prod"
        assert runtime_env.is_production() is True

    def test_blank_environment_name_falls_back_to_development(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "   ")
        assert runtime_env.environment_name() == "development"
        assert runtime_env.is_production() is False

    def test_resolve_api_keys_reads_environ_when_raw_keys_is_none(self):
        assert runtime_env.resolve_api_keys(None, {"OOBIR_API_KEYS": "a,b, ,a"}) == {
            "a",
            "b",
        }

    def test_resolve_api_keys_reads_process_environment(self, monkeypatch):
        monkeypatch.setenv("OOBIR_API_KEYS", "env-key, env-key-two")
        assert runtime_env.resolve_api_keys(None) == {"env-key", "env-key-two"}

    def test_production_keys_from_process_environment(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "production")
        monkeypatch.setenv("OOBIR_API_KEYS", "env-key")
        assert runtime_env.resolve_api_keys(None) == {"env-key"}

    def test_production_missing_process_environment_keys_fail(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "prod")
        monkeypatch.delenv("OOBIR_API_KEYS", raising=False)
        with pytest.raises(RuntimeError, match="OOBIR_API_KEYS"):
            runtime_env.resolve_api_keys(None)

    def test_pg_password_reads_process_environment_and_trims(self, monkeypatch):
        monkeypatch.setenv("PGPASSWORD", "  from-env  ")
        assert runtime_env.resolve_pg_password() == "from-env"

    def test_production_missing_process_environment_password_fails(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "production")
        monkeypatch.delenv("PGPASSWORD", raising=False)
        with pytest.raises(RuntimeError, match="PGPASSWORD"):
            runtime_env.resolve_pg_password()


class TestRuntimeEnvEdgeCases:
    @pytest.mark.parametrize("value", ["true", "false", "1", "0", "42"])
    def test_boolean_and_number_like_environment_names_are_not_production(self, value):
        assert runtime_env.is_production({"OOBIR_ENV": value}) is False

    @pytest.mark.parametrize("value", [None, "", "   ", " , , "])
    def test_missing_or_blank_process_api_keys_use_development_fallback(
        self, value, monkeypatch
    ):
        monkeypatch.setenv("OOBIR_ENV", "development")
        if value is None:
            monkeypatch.delenv("OOBIR_API_KEYS", raising=False)
        else:
            monkeypatch.setenv("OOBIR_API_KEYS", value)

        assert runtime_env.resolve_api_keys() == {runtime_env.DEV_API_KEY_FALLBACK}

    def test_explicit_api_keys_take_precedence_over_environments(self, monkeypatch):
        monkeypatch.setenv("OOBIR_API_KEYS", "process-key")
        assert runtime_env.resolve_api_keys(
            " explicit-key ",
            {
                "OOBIR_ENV": "development",
                "OOBIR_API_KEYS": "mapping-key",
            },
        ) == {"explicit-key"}

    def test_explicit_environment_mapping_precedes_process_api_keys(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "production")
        monkeypatch.setenv("OOBIR_API_KEYS", "process-key")

        assert runtime_env.resolve_api_keys(
            None, {"OOBIR_ENV": "development", "OOBIR_API_KEYS": "  "}
        ) == {runtime_env.DEV_API_KEY_FALLBACK}

    def test_blank_process_password_uses_development_fallback(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "development")
        monkeypatch.setenv("PGPASSWORD", "   ")

        assert runtime_env.resolve_pg_password() == runtime_env.DEV_PGPASSWORD_FALLBACK

    def test_explicit_environment_mapping_precedes_process_password(self, monkeypatch):
        monkeypatch.setenv("OOBIR_ENV", "production")
        monkeypatch.setenv("PGPASSWORD", "process-password")

        assert (
            runtime_env.resolve_pg_password(
                {"OOBIR_ENV": "development", "PGPASSWORD": "  mapped-password  "}
            )
            == "mapped-password"
        )
