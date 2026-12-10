"""Tests that the ML package and the API import heavy libraries lazily.

``flow_api`` imports ``ml`` at startup but most deployments never touch an ML
route, so importing the package must not pull scikit-learn into the process.
Each check runs in a fresh interpreter because the test session itself imports
the ML modules for other tests.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import ml

REPO_ROOT = Path(__file__).resolve().parents[1]

# ``flow`` (and therefore ``flow_api``) returns status 120 from interpreter
# shutdown in this environment. The assertions only care about import-time
# state, so flush stdout and exit explicitly to keep the helper deterministic.
_CLEAN_EXIT = "\nimport os as _os, sys as _sys\n_sys.stdout.flush()\n_os._exit(0)\n"


def _run_python(code: str) -> str:
    """Run ``code`` in a fresh interpreter rooted at the repository checkout."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, "-c", code + _CLEAN_EXIT],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_importing_ml_does_not_load_sklearn_or_pandas():
    output = _run_python(
        "import sys; import ml; "
        "print('sklearn' in sys.modules, 'pandas' in sys.modules)"
    )
    assert output == "False False"


def test_importing_flow_api_does_not_load_sklearn():
    output = _run_python("import sys; import flow_api; print('sklearn' in sys.modules)")
    assert output == "False"


def test_submodules_load_on_first_access_and_are_cached():
    output = _run_python(
        "import sys; import ml; "
        "assert 'ml.registry' not in sys.modules; "
        "registry = ml.registry; "
        "assert 'ml.registry' in sys.modules; "
        "assert ml.registry is registry; "
        "print(registry.__name__)"
    )
    assert output == "ml.registry"


def test_dir_lists_submodules_without_importing_them():
    output = _run_python(
        "import sys; import ml; "
        "assert 'ml.model' not in sys.modules; "
        "assert 'model' in dir(ml); "
        "assert 'ml.model' not in sys.modules; "
        "print('ok')"
    )
    assert output == "ok"


def test_dir_lists_public_submodules_in_process_without_importing(monkeypatch):
    """``__dir__`` powers shell completion without importing any submodule."""
    monkeypatch.setattr(
        ml.importlib,
        "import_module",
        lambda name, *args, **kwargs: pytest.fail(f"__dir__ imported {name}"),
    )

    names = ml.__dir__()

    assert names == sorted(set(names))
    assert set(ml.__all__) <= set(names)
    assert "not_a_module" not in names
    assert dir(ml) == names


def test_all_declared_submodules_are_available():
    for name in ml.__all__:
        module = getattr(ml, name)
        assert module.__name__ == f"ml.{name}"


def test_unknown_attribute_raises_attribute_error():
    with pytest.raises(AttributeError, match="not_a_module"):
        _ = ml.not_a_module
