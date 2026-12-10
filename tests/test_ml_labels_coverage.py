"""Focused offline tests for ml.labels feature-column selection edge cases."""

import os
import sys
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ml import labels


def _price_df(days: int = 5) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Date": pd.date_range("2024-01-01", periods=days, freq="D"),
            "Open": [100.0 + i for i in range(days)],
            "High": [101.0 + i for i in range(days)],
            "Low": [99.0 + i for i in range(days)],
            "Close": [100.5 + i for i in range(days)],
            "Volume": [1_000_000 + i for i in range(days)],
        }
    )


class TestComputeFeatureRowsSelection(unittest.TestCase):
    def test_returns_empty_when_no_requested_columns_are_present(self):
        indicators = pd.DataFrame({"unrelated": [1.0, 2.0]})

        with patch("ml.features.compute_indicators", return_value=indicators):
            rows = labels.compute_feature_rows(_price_df(), feature_columns=["returns"])

        self.assertTrue(rows.empty)

    def test_returns_only_selected_columns_that_exist(self):
        indicators = pd.DataFrame(
            {"ret_1": [0.01], "RSI_14": [55.0], "unrelated": [1.0]}
        )

        with patch("ml.features.compute_indicators", return_value=indicators):
            rows = labels.compute_feature_rows(
                _price_df(), feature_columns=["returns", "rsi"]
            )

        self.assertEqual(rows.columns.tolist(), ["ret_1", "RSI_14"])


if __name__ == "__main__":
    unittest.main()
