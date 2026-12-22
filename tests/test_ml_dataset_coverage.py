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

    def test_malformed_record_containers_return_none(self):
        # Cache or API payloads can carry scalars or strings where a table is
        # expected. The normalizer should reject them, not raise from pandas.
        payloads = (
            {"data": "not a table"},
            {"data": 5},
            {"rows": 5},
            {"data": {"Close": 1.0}},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                self.assertIsNone(dataset.payload_to_frame(payload))

    def test_labelled_frame_for_malformed_payload_is_empty(self):
        result = dataset.labelled_frame_for_payload({"data": "not a table"})
        self.assertTrue(result.empty)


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

    def test_empty_historical_filename_is_ignored(self):
        with (
            patch.object(dataset.os.path, "exists", return_value=False),
            patch.object(
                dataset,
                "historical_files",
                return_value=[
                    "/tmp/_price_history_all.json",
                    "/tmp/ZZZ_price_history_all.json",
                ],
            ),
        ):
            self.assertEqual(dataset.ticker_filenames(), ["ZZZ"])


class TestPayloadToFrameAdditionalEdges(unittest.TestCase):
    def test_empty_normalized_frame_is_not_labelled(self):
        frame = dataset.pd.DataFrame()
        with (
            patch.object(dataset, "payload_to_frame", return_value=frame),
            patch.object(dataset.labels, "build_labelled_frame") as build_labelled,
        ):
            result = dataset.labelled_frame_for_payload({"data": []})

        self.assertTrue(result.empty)
        build_labelled.assert_not_called()

    def test_payload_without_close_column_returns_none(self):
        payload = {
            "data": [
                {"Date": "2024-01-01", "Open": 1.0, "High": 2.0, "Low": 0.5}
            ]
        }
        self.assertIsNone(dataset.payload_to_frame(payload))

    def test_malformed_row_dataframe_error_returns_none(self):
        payload = {"data": [{"Close": 1.0}, 42]}
        with patch.object(dataset.pd, "DataFrame", side_effect=ValueError):
            self.assertIsNone(dataset.payload_to_frame(payload))
