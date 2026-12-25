"""Offline edge-case tests for ML backtest metrics and input rows."""

import os
import sys
import unittest
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ml import backtest


def _frame(rows: int = 70) -> pd.DataFrame:
    """Build enough deterministic rows to run a backtest fold."""
    return pd.DataFrame(
        {
            "Date": pd.date_range("2024-01-01", periods=rows, freq="D"),
            "ret_1": [float(i) for i in range(rows)],
            "target": ["UP" if i % 2 == 0 else "DOWN" for i in range(rows)],
        }
    )


class TestBacktestEdges(unittest.TestCase):
    def test_none_and_empty_frames_return_empty_metrics(self):
        for frame in (None, pd.DataFrame()):
            with self.subTest(frame=frame):
                result = backtest.run_backtest(frame)

                self.assertEqual(result["n_samples"], 0)
                self.assertEqual(result["error"], "No labelled rows available")
                self.assertEqual(result["classes"], [])
                self.assertEqual(result["accuracy"], 0.0)

    def test_empty_labels_return_empty_metrics(self):
        result = backtest._score([], [], horizon=5)

        self.assertEqual(result["n_samples"], 0)
        self.assertEqual(result["error"], "No labelled rows available")
        self.assertEqual(result["precision"], {})
        self.assertEqual(result["recall"], {})
        self.assertEqual(result["f1"], {})

    def test_zero_denominators_in_classification_metrics_return_zero(self):
        result = backtest._score(["DOWN", "UP"], ["UP", "UP"], horizon=5)

        self.assertEqual(result["precision"]["DOWN"], 0.0)
        self.assertEqual(result["recall"]["DOWN"], 0.0)
        self.assertEqual(result["f1"]["DOWN"], 0.0)
        self.assertEqual(backtest._safe_div(1, 0), 0.0)
        self.assertEqual(backtest._safe_div(0, 0), 0.0)

    def test_missing_target_column_raises_key_error(self):
        with self.assertRaisesRegex(KeyError, "target"):
            backtest.run_backtest(_frame().drop(columns=["target"]), min_train=60)

    def test_missing_labels_and_malformed_feature_rows_are_passed_through(self):
        fitted_labels = []
        predicted_features = []

        class SpyEstimator:
            def fit(self, features, labels):
                fitted_labels.extend(labels.tolist())
                return self

            def predict(self, features):
                predicted_features.extend(features["ret_1"].tolist())
                return np.array(["UP"] * len(features))

        frame = _frame()
        frame.loc[0, "target"] = None
        # ret_1 is float64, so a string cannot be assigned in place on pandas 2.x/3.x.
        # Widen the column to object first so the malformed value reaches the estimator.
        frame["ret_1"] = frame["ret_1"].astype(object)
        frame.loc[69, "ret_1"] = "malformed"
        frame.loc[69, "target"] = np.nan

        # pandas 3 keeps missing labels as float NaN through astype(str), so the
        # rows do reach the estimator, but scoring then fails while sorting the
        # mixed float/str class set. Record that current behavior.
        with (
            mock.patch.object(backtest, "fast_estimator", return_value=SpyEstimator()),
            self.assertRaises(TypeError),
        ):
            backtest.run_backtest(frame, folds=2, min_train=60)

        self.assertTrue(any(pd.isna(label) for label in fitted_labels))
        self.assertEqual(predicted_features[-1], "malformed")


if __name__ == "__main__":
    unittest.main()
