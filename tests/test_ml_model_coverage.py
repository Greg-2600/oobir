"""Offline coverage for the remaining ml.model fallback paths.

These tests avoid fitting real estimators and never touch the network. They
exercise the estimator-importance fallback, the feature-column fallback in
``train_on_frame`` and the sampling/error handling in
``_permutation_importances``.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from ml import features, model


class _RecordingEstimator:
    """Minimal estimator that records the feature columns it was fitted on."""

    def __init__(self):
        self.fit_columns = None

    def fit(self, X, y):
        self.fit_columns = list(X.columns)
        return self


class TestFeatureImportanceFallback(unittest.TestCase):
    def test_builtin_feature_importances_are_sorted_and_truncated(self):
        predictor = model.Predictor(
            estimator=SimpleNamespace(feature_importances_=np.array([0.1, 0.6, 0.3])),
            feature_names=["low", "high", "mid"],
            classes=["UP", "DOWN"],
            meta={},
        )

        result = model.Predictor.feature_importance(predictor, top_n=2)

        self.assertEqual(
            result,
            [
                {"feature": "high", "importance": 0.6},
                {"feature": "mid", "importance": 0.3},
            ],
        )

    def test_estimator_without_importances_returns_empty_list(self):
        predictor = model.Predictor(
            estimator=SimpleNamespace(),
            feature_names=["only"],
            classes=["UP", "DOWN"],
            meta={},
        )

        self.assertEqual(model.Predictor.feature_importance(predictor), [])


class TestTrainOnFrameFeatureFallback(unittest.TestCase):
    def test_unknown_requested_columns_fall_back_to_frame_features(self):
        frame = pd.DataFrame({"ret_1": [0.01, -0.02], "target": ["UP", "DOWN"]})
        estimator = _RecordingEstimator()

        with (
            patch.object(model, "build_estimator", return_value=estimator),
            patch.object(model, "_permutation_importances", return_value=[]),
        ):
            predictor = model.train_on_frame(
                frame, feature_columns=["not_a_real_feature"]
            )

        self.assertEqual(predictor.feature_names, ["ret_1"])
        self.assertEqual(estimator.fit_columns, ["ret_1"])
        self.assertTrue(set(predictor.feature_names).issubset(features.FEATURE_COLUMNS))

    def test_precomputed_feature_importances_skip_recomputation(self):
        frame = pd.DataFrame({"ret_1": [0.01, -0.02], "target": ["UP", "DOWN"]})
        estimator = _RecordingEstimator()
        supplied = [{"feature": "ret_1", "importance": 0.5}]

        with (
            patch.object(model, "build_estimator", return_value=estimator),
            patch.object(model, "_permutation_importances") as permutation,
        ):
            predictor = model.train_on_frame(
                frame, meta={"feature_importances": supplied}
            )

        permutation.assert_not_called()
        self.assertIs(predictor.meta["feature_importances"], supplied)
        self.assertEqual(predictor.feature_names, ["ret_1"])


class TestPermutationImportances(unittest.TestCase):
    def test_large_frames_are_sampled_to_one_thousand_rows(self):
        frame = pd.DataFrame({"ret_1": np.arange(1201, dtype=float)})
        labels = pd.Series(["UP"] * 1201)
        importances = MagicMock(importances_mean=np.array([0.25]))

        with patch(
            "sklearn.inspection.permutation_importance", return_value=importances
        ) as permutation:
            result = model._permutation_importances(
                MagicMock(), frame, labels, ["ret_1"]
            )

        sampled_x, sampled_y = permutation.call_args.args[1:3]
        self.assertEqual(len(sampled_x), 1000)
        self.assertEqual(len(sampled_y), 1000)
        self.assertEqual(result, [{"feature": "ret_1", "importance": 0.25}])

    def test_permutation_failure_degrades_to_empty_list(self):
        frame = pd.DataFrame({"ret_1": [0.01, 0.02]})
        labels = pd.Series(["UP", "DOWN"])

        with patch(
            "sklearn.inspection.permutation_importance",
            side_effect=RuntimeError("estimator exploded"),
        ):
            result = model._permutation_importances(
                MagicMock(), frame, labels, ["ret_1"]
            )

        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
