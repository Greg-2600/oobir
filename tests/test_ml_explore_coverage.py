"""Offline coverage for the remaining ml.explore orchestration branches.

These tests exercise the non-DataFrame payload path plus the empty-label and
empty-live-feature error branches. Everything runs locally with deterministic
synthetic prices; no network or model API is used.
"""

import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from ml import explore


def _price_frame(rows: int = 150) -> pd.DataFrame:
    """Synthetic OHLCV frame with a varied, deterministic close series."""
    return pd.DataFrame(
        {
            "Date": pd.date_range("2024-01-01", periods=rows, freq="D"),
            "Close": [100.0 + (i % 7) for i in range(rows)],
            "Volume": [1_000_000 + i for i in range(rows)],
        }
    )


class TestExplorePayloadPath(unittest.TestCase):
    def test_dict_payload_is_normalised_and_backtested(self):
        frame = _price_frame(200)
        payload = {"data": frame.to_dict(orient="records")}

        result = explore.explore(
            payload,
            {
                "model_name": "hist_gbm",
                "horizon": 5,
                "feature_groups": ["returns", "trend"],
                "folds": 2,
                "max_train": 120,
            },
        )

        self.assertIn(result["direction"], {"UP", "DOWN", "FLAT"})
        self.assertGreater(result["n_samples"], 0)
        self.assertIn("backtest", result)


class TestExploreErrorPaths(unittest.TestCase):
    def test_empty_labelled_frame_raises(self):
        with (
            patch.object(
                explore.labels, "build_labelled_frame", return_value=pd.DataFrame()
            ),
            self.assertRaisesRegex(ValueError, "No labelled rows"),
        ):
            explore.explore(_price_frame(), {"horizon": 5})

    def test_empty_live_feature_vector_raises(self):
        labelled = pd.DataFrame({"target": ["UP"], "ret_1": [0.1]})

        with (
            patch.object(explore.labels, "build_labelled_frame", return_value=labelled),
            patch.object(explore.model, "train_on_frame", return_value=MagicMock()),
            patch.object(
                explore.features, "compute_indicators", return_value=pd.DataFrame()
            ),
            self.assertRaisesRegex(ValueError, "live feature vector"),
        ):
            explore.explore(_price_frame(), {"horizon": 5})


if __name__ == "__main__":
    unittest.main()
