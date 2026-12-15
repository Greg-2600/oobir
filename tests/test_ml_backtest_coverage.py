"""Focused offline tests for ml.backtest walk-forward guard branches."""

import os
import sys
import unittest
from unittest import mock

import numpy as np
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

    def test_frame_without_date_column_is_backtested_in_input_order(self):
        # Multi-ticker frames may not carry a Date column; the walk-forward
        # split then follows the row order as supplied instead of failing.
        result = backtest.run_backtest(
            _frame(70).drop(columns=["Date"]),
            folds=2,
            min_train=60,
        )

        self.assertNotIn("error", result)
        self.assertEqual(result["n_samples"], 10)
        self.assertEqual(result["horizon_days"], backtest.config.HORIZON_DAYS)

    def test_frames_at_or_below_the_minimum_training_size(self):
        cases = (
            (69, False),
            (70, True),
        )
        for rows, expected_valid in cases:
            with self.subTest(rows=rows):
                result = backtest.run_backtest(
                    _frame(rows),
                    folds=2,
                    min_train=60,
                )

                self.assertEqual(result["n_samples"] > 0, expected_valid)
                self.assertEqual("error" in result, not expected_valid)

    def test_non_positive_fold_count_is_clamped_to_one(self):
        for folds in (0, -3):
            with self.subTest(folds=folds):
                result = backtest.run_backtest(
                    _frame(70),
                    folds=folds,
                    min_train=60,
                )

                self.assertEqual(result["folds"], 1)
                self.assertGreater(result["n_samples"], 0)

    def test_max_train_caps_the_training_window_for_every_fold(self):
        fit_sizes = []

        class SpyEstimator:
            def fit(self, X, y):
                fit_sizes.append(len(X))
                return self

            def predict(self, X):
                return np.array(["UP"] * len(X))

        with mock.patch.object(backtest, "fast_estimator", return_value=SpyEstimator()):
            result = backtest.run_backtest(
                _frame(200),
                folds=3,
                min_train=60,
                max_train=50,
            )

        self.assertGreater(result["n_samples"], 0)
        self.assertEqual(fit_sizes, [50, 50, 50, 50])

    def test_max_train_keeps_shorter_training_windows_unchanged(self):
        fit_sizes = []

        class SpyEstimator:
            def fit(self, X, y):
                fit_sizes.append(len(X))
                return self

            def predict(self, X):
                return np.array(["UP"] * len(X))

        with mock.patch.object(backtest, "fast_estimator", return_value=SpyEstimator()):
            result = backtest.run_backtest(
                _frame(200),
                folds=3,
                min_train=60,
                max_train=80,
            )

        self.assertGreater(result["n_samples"], 0)
        self.assertEqual(fit_sizes, [60, 80, 80, 80])

    def test_custom_model_name_is_reported_in_the_result(self):
        result = backtest.run_backtest(
            _frame(70),
            folds=2,
            min_train=60,
            model_name="extra_trees",
        )

        self.assertEqual(result["model_name"], "extra_trees")
        self.assertEqual(result["n_features"], 1)
        self.assertGreater(result["n_samples"], 0)


if __name__ == "__main__":
    unittest.main()
