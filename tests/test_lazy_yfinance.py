"""Tests that the API imports yfinance lazily.

``yfinance`` drags in a large dependency graph (``curl_cffi``, ``bs4``, and
provider helpers). The API only needs it while serving a market-data request,
so importing ``flow`` or ``flow_api`` must not load it.

Each check runs in a fresh interpreter because the test session itself imports
yfinance for other tests.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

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


def test_importing_flow_does_not_load_yfinance():
    output = _run_python(
        "import sys; import flow; "
        "print('yfinance' in sys.modules, 'curl_cffi' in sys.modules)"
    )
    assert output == "False False"


def test_importing_flow_api_does_not_load_yfinance():
    output = _run_python(
        "import sys; import flow_api; "
        "print('yfinance' in sys.modules, 'curl_cffi' in sys.modules)"
    )
    assert output == "False False"


def test_flow_yf_attribute_imports_yfinance_on_first_access():
    output = _run_python(
        "import sys; import flow; "
        "assert 'yfinance' not in sys.modules; "
        "yf = flow.yf; "
        "assert yf.__name__ == 'yfinance'; "
        "assert 'yfinance' in sys.modules; "
        "print(yf.__name__)"
    )
    assert output == "yfinance"
