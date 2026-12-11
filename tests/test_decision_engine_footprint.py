"""The decision engine must not pull NumPy into the default web path.

Every stock page asks for a decision-engine payload. That route used NumPy only
to compute a population standard deviation and a Pearson correlation, which
kept the full numeric stack resident in API workers that otherwise serve cached
JSON. The engine now uses plain Python helpers. Run it in a fresh interpreter
and assert NumPy stays lazy, mirroring ``test_lazy_data_stack.py``.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_api

REPO_ROOT = Path(__file__).resolve().parents[1]

# ``flow_api`` exits with status 120 from interpreter shutdown in this
# environment. Flush stdout and leave explicitly so the helper only reports the
# assertions that matter.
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


class TestDecisionEngineFootprint(unittest.TestCase):
    """The hot route should stay free of the NumPy dependency graph."""

    def test_decision_engine_keeps_numpy_lazy(self):
        output = _run_python(
            textwrap.dedent(
                """
                import math
                import sys
                from unittest.mock import patch

                import flow_api

                assert "numpy" not in sys.modules, "flow_api import loaded numpy"

                fundamentals = {
                    "trailingPE": 20.0,
                    "dividendYield": 0.02,
                    "returnOnEquity": 0.2,
                    "sector": "Technology",
                }
                closes = [100.0 + math.sin(index / 3.0) for index in range(121)]
                prices = {"data": [{"Close": value} for value in closes]}
                holdings = ["MSFT", "NVDA"]
                fundamentals_by_symbol = {
                    "AAPL": fundamentals,
                    **{symbol: dict(fundamentals) for symbol in holdings},
                }
                prices_by_symbol = {
                    "AAPL": prices,
                    **{symbol: prices for symbol in holdings},
                }

                with (
                    patch.object(
                        flow_api,
                        "get_fundamentals_payload",
                        side_effect=lambda symbol: fundamentals_by_symbol[symbol],
                    ),
                    patch.object(
                        flow_api,
                        "get_price_history_payload",
                        side_effect=lambda symbol: prices_by_symbol[symbol],
                    ),
                    patch.object(
                        flow_api,
                        "_prefetch_portfolio_market_data",
                        return_value=None,
                    ),
                    patch.object(flow_api.db, "get_cached_data", return_value=None),
                    patch.object(
                        flow_api.db, "set_cached_data", return_value=True
                    ),
                ):
                    payload = flow_api.get_decision_engine_payload(
                        "AAPL", holdings
                    )

                assert payload["symbol"] == "AAPL", payload
                assert payload["metrics"]["annualized_volatility"] > 0, payload
                assert (
                    payload["portfolio_adjustments"]["correlation_penalty"] > 0
                ), payload
                print("numpy" in sys.modules)
                """
            )
        )
        self.assertEqual(output, "False")


class TestDecisionEngineHelpers(unittest.TestCase):
    """The plain-Python helpers must match the NumPy behaviour they replaced."""

    def test_population_stddev_uses_ddof_zero(self):
        self.assertAlmostEqual(
            flow_api._population_stddev([1.0, 2.0, 3.0, 4.0]),
            math.sqrt(1.25),
        )
        self.assertEqual(flow_api._population_stddev([]), 0.0)

    def test_pearson_correlation_detects_direction(self):
        self.assertAlmostEqual(
            flow_api._pearson_correlation([1.0, 2.0, 3.0], [2.0, 4.0, 6.0]),
            1.0,
        )
        self.assertAlmostEqual(
            flow_api._pearson_correlation([1.0, 2.0, 3.0], [6.0, 4.0, 2.0]),
            -1.0,
        )

    def test_pearson_correlation_is_nan_for_constant_series(self):
        self.assertTrue(
            math.isnan(flow_api._pearson_correlation([1.0, 1.0], [2.0, 3.0]))
        )
        self.assertTrue(math.isnan(flow_api._pearson_correlation([1.0], [2.0])))

    def test_pearson_correlation_is_nan_when_variance_overflows(self):
        self.assertTrue(
            math.isnan(flow_api._pearson_correlation([1e154, -1e154], [1.0, 2.0]))
        )


if __name__ == "__main__":
    unittest.main()
