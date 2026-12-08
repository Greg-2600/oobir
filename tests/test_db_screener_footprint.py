"""The DB screener must not load numpy or pandas just to clean numeric cells.

The dashboard calls ``/api/fundamentals-db?limit=500`` on load. Importing the
numeric stack there added tens of megabytes to an API worker for every such
request even though the route only needs to replace NaN with ``null``. Run the
route in a fresh interpreter and assert both the serialized payload and that
neither library was loaded.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# ``flow`` (and therefore anything importing it) exits with status 120 from
# interpreter shutdown in this environment. Flush and leave explicitly so the
# helper only reports the assertions that matter.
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


def test_db_screener_serializes_rows_without_loading_numeric_libraries():
    output = _run_python(
        textwrap.dedent(
            """
            import json
            import sys
            from datetime import datetime
            from unittest.mock import MagicMock, patch

            import routers.database as rdb

            cursor = MagicMock()
            cursor.fetchall.return_value = [
                {
                    "ticker": "AAPL",
                    "fetched_at": datetime(2024, 1, 2, 3, 4, 5),
                    "market_cap": float("nan"),
                    "trailing_pe": 25.5,
                    "sector": None,
                }
            ]
            conn = MagicMock()
            conn.cursor.return_value.__enter__.return_value = cursor
            conn.cursor.return_value.__exit__.return_value = False

            with patch.object(rdb.db_timescale, "get_conn", return_value=conn):
                response = rdb.list_fundamentals_db(limit=1)

            payload = json.loads(response.body)
            assert payload["count"] == 1, payload
            row = payload["results"][0]
            assert row == {
                "ticker": "AAPL",
                "fetched_at": "2024-01-02T03:04:05",
                "market_cap": None,
                "trailing_pe": 25.5,
                "sector": None,
            }, row
            print("pandas" in sys.modules, "numpy" in sys.modules)
            """
        )
    )

    assert output == "False False"
