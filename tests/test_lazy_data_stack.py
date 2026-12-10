"""Tests that the API imports pandas and numpy only on first use.

pandas drags numpy and a large dependency graph into every worker process.
Most API requests serve cached JSON or health checks, so a fresh interpreter
must be able to import ``flow``/``flow_api`` without loading either library.
Each check runs in a fresh interpreter because the test session itself imports
pandas and numpy for data tests.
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


def test_importing_flow_does_not_load_pandas_or_numpy():
    output = _run_python(
        "import sys; import flow; "
        "print('pandas' in sys.modules, 'numpy' in sys.modules)"
    )
    assert output == "False False"


def test_importing_flow_api_does_not_load_pandas_or_numpy():
    output = _run_python(
        "import sys; import flow_api; "
        "print('pandas' in sys.modules, 'numpy' in sys.modules)"
    )
    assert output == "False False"


def test_importing_flow_api_does_not_load_http_or_database_clients():
    output = _run_python(
        "import sys; import flow_api; "
        "print('requests' in sys.modules, 'psycopg2' in sys.modules)"
    )
    assert output == "False False"


def test_importing_flow_does_not_load_http_or_database_clients():
    output = _run_python(
        "import sys; import flow; "
        "print('requests' in sys.modules, 'psycopg2' in sys.modules)"
    )
    assert output == "False False"


def test_serializing_plain_json_does_not_load_pandas_or_numpy():
    output = _run_python(
        "import sys; import flow_api; "
        "payload = {'symbol': 'AAPL', 'price': 150.25, 'active': True, "
        "'none': None, 'rows': [{'close': 1.5}, {'close': 2.0}]}; "
        "serialized = flow_api.serialize_value(payload); "
        "assert serialized == payload, serialized; "
        "print('pandas' in sys.modules, 'numpy' in sys.modules)"
    )
    assert output == "False False"


def test_lazy_pandas_proxy_imports_on_first_access():
    output = _run_python(
        "import sys; import flow; "
        "assert 'pandas' not in sys.modules; "
        "frame = flow.pd.DataFrame({'close': [1.0, 2.0]}); "
        "print(frame['close'].sum(), 'pandas' in sys.modules)"
    )
    assert output == "3.0 True"


def test_lazy_numpy_proxy_imports_on_first_access():
    output = _run_python(
        "import sys; import flow_api; "
        "assert 'numpy' not in sys.modules; "
        "values = flow_api.np.array([1.0, 2.0]); "
        "print(values.sum(), 'numpy' in sys.modules)"
    )
    assert output == "3.0 True"


def test_serializing_numpy_and_pandas_scalars_still_works():
    output = _run_python(
        "import sys; import numpy as np; import pandas as pd; import flow_api; "
        "assert flow_api.serialize_value(np.float64('nan')) is None; "
        "assert flow_api.serialize_value(np.float64('inf')) == 'Infinity'; "
        "assert flow_api.serialize_value(np.int64(7)) == 7; "
        "stamp = pd.Timestamp('2024-01-02T03:04:05'); "
        "assert flow_api.serialize_value(stamp) == stamp.isoformat(); "
        "delta = pd.Timedelta('1 day'); "
        "assert flow_api.serialize_value(delta) == delta.isoformat(); "
        "print('ok')"
    )
    assert output == "ok"
