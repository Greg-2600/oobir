"""Offline mypy check for the HTTP routers and the version helper."""

import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_mypy_config_limits_the_first_slice_to_routers():
    """The documented command stays on routers/ and app_version.py."""
    config = (ROOT / "mypy.ini").read_text(encoding="utf-8")
    assert "files = routers, app_version.py" in config
    assert "ignore_missing_imports = True" in config
    assert "follow_imports = silent" in config


def test_mypy_routers_and_app_version_are_clean():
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
                "routers",
                "app_version.py",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    assert result.returncode == 0, result.stdout + result.stderr
