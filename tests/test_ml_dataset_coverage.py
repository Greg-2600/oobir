"""Offline unit tests for the uncovered branches of ml.dataset."""

import os
import sys
import unittest
from unittest.mock import mock_open, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ml import dataset


class TestPayloadToFrameEdgeCases(unittest.TestCase):
    def test_malformed_json_string_returns_none(self):
        self.assertIsNone(dataset.payload_to_frame("{not-json"))

    def test_unsupported_payload_types_return_none(self):
        for payload in (42, 3.5, object()):
            with self.subTest(payload=payload):
                self.assertIsNone(dataset.payload_to_frame(payload))

    def test_empty_data_and_rows_return_none(self):
        self.assertIsNone(dataset.payload_to_frame({"data": []}))
        self.assertIsNone(dataset.payload_to_frame({"rows": []}))

    def test_data_wins_over_rows(self):
        records = [{"Close": 2.0}, {"Close": 1.0}]
        result = dataset.payload_to_frame({"data": records, "rows": [{"Close": 9.0}]})
        self.assertEqual(list(result["Close"]), [2.0, 1.0])

    def test_tuple_of_records_is_accepted(self):
        result = dataset.payload_to_frame(({"Close": 1.0}, {"Close": 2.0}))
        self.assertEqual(list(result["Close"]), [1.0, 2.0])


class TestTickerFilenamesEdgeCases(unittest.TestCase):
    def test_missing_ticker_lists_are_skipped(self):
        with (
            patch.object(dataset.os.path, "exists", return_value=False),
            patch.object(
                dataset,
                "historical_files",
                return_value=["/tmp/ZZZ_price_history_all.json"],
            ),
        ):
            self.assertEqual(dataset.ticker_filenames(), ["ZZZ"])

    def test_tickers_are_deduplicated_across_lists_and_files(self):
        contents = {
            "sp500_tickers.txt": "AAA\n\nBBB\nAAA\n",
            "sp500_missing_tickers.txt": "BBB\nCCC\n",
        }

        def fake_open(path, *args, **kwargs):
            return mock_open(read_data=contents[os.path.basename(path)])()

        with (
            patch.object(dataset.os.path, "exists", return_value=True),
            patch("builtins.open", side_effect=fake_open),
            patch.object(
                dataset,
                "historical_files",
                return_value=[
                    "/tmp/CCC_price_history_all.json",
                    "/tmp/DDD_price_history_all.json",
                ],
            ),
        ):
            self.assertEqual(dataset.ticker_filenames(), ["AAA", "BBB", "CCC", "DDD"])
