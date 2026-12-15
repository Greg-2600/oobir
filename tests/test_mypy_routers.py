"""Offline mypy check for the configured local type-checking slice."""

import configparser
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_FILES = {
    "routers",
    "ml",
    "scripts",
    "app_version.py",
    "fastapi_app.py",
    "api_errors.py",
    "lazy_import.py",
    "rate_limit.py",
    "runtime_env.py",
    "job_lock.py",
    "request_metrics.py",
    "sp500_universe.py",
    "market_data_fallback.py",
    "llm_backends.py",
    "db_timescale.py",
    "db.py",
    "flow_api.py",
    "flow.py",
}


def test_mypy_config_covers_the_documented_slice():
    """The widened slice lists the routers, ml package, scripts, metrics, cache, and helpers."""
    parser = configparser.ConfigParser()
    parser.read(ROOT / "mypy.ini", encoding="utf-8")
    config = parser["mypy"]
    configured = {item.strip() for item in config["files"].split(",") if item.strip()}
    assert configured == EXPECTED_FILES
    assert "db.py" in configured
    assert "flow_api.py" in configured
    assert "flow.py" in configured
    assert "ml" in configured
    assert "scripts" in configured
    assert "request_metrics.py" in configured
    assert config["ignore_missing_imports"] == "True"
    assert config["follow_imports"] == "silent"


def test_readme_mypy_scope_names_every_configured_entry():
    """README's mypy scope paragraph must match every entry in mypy.ini."""
    parser = configparser.ConfigParser()
    parser.read(ROOT / "mypy.ini", encoding="utf-8")
    configured = {
        item.strip() for item in parser["mypy"]["files"].split(",") if item.strip()
    }
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("That file checks ")
    end = readme.index("It includes", start)
    documented = {
        entry.removesuffix("/") for entry in re.findall(r"`([^`]+)`", readme[start:end])
    }
    assert configured - documented == set(), (
        f"README mypy scope is missing {sorted(configured - documented)}"
    )
    assert documented - configured == set(), (
        f"README mypy scope lists entries not in mypy.ini: "
        f"{sorted(documented - configured)}"
    )


def test_mypy_configured_scope_is_clean():
    """Run mypy on the configured scope with no network and no shared cache."""
    pytest.importorskip("mypy", reason="mypy is not installed")
    with tempfile.TemporaryDirectory(prefix="oobir-mypy-") as cache_dir:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "mypy",
                "--config-file",
                str(ROOT / "mypy.ini"),
                "--no-incremental",
                "--cache-dir",
                cache_dir,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    assert result.returncode == 0, result.stdout + result.stderr
