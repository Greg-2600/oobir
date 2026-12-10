"""Focused offline tests for ml.backtest walk-forward guard branches."""

import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ml import backtest


def _frame(rows: int, feature: str = "ret_1") -> pd.DataFrame:
    """Deterministic feature/target frame with alternating classes."""
    return pd.DataFrame(
        {
            "Date": pd.date_range("2024-01-01", periods=rows, freq="D"),
            feature: [float(i % 7) for i in range(rows)],
            "target": ["UP" if i % 2 == 0 else "DOWN" for i in range(rows)],
        }
    )


class TestBacktestGuardBranches(unittest.TestCase):
    def test_insufficient_rows_returns_error(self):
        result = backtest.run_backtest(_frame(20), min_train=60)

        self.assertEqual(result["n_samples"], 0)
        self.assertEqual(result["error"], "Insufficient data for backtest")

    def test_missing_feature_columns_returns_error(self):
        result = backtest.run_backtest(
            _frame(70),
            feature_columns=["does_not_exist"],
            min_train=60,
        )

        self.assertEqual(result["n_samples"], 0)
        self.assertEqual(result["error"], "No feature columns available")

    def test_fold_count_larger_than_remaining_rows_uses_single_row_step(self):
        result = backtest.run_backtest(
            _frame(70),
            folds=20,
            min_train=60,
            max_train=None,
        )

        self.assertEqual(result["folds"], 20)
        self.assertEqual(result["n_features"], 1)
        self.assertGreater(result["n_samples"], 0)


if __name__ == "__main__":
    unittest.main()
