"""Offline coverage for the remaining ml.features branches."""

import pandas as pd

from ml import features


def test_resolve_feature_columns_all_unknown_falls_back_to_all():
    columns = features.resolve_feature_columns(["unknown_group", "also_unknown"])

    assert columns == features.FEATURE_COLUMNS


def test_resolve_feature_columns_deduplicates_repeated_groups():
    columns = features.resolve_feature_columns(["returns", "returns", "rsi"])

    expected = [
        column
        for column in features.FEATURE_COLUMNS
        if column in features.FEATURE_GROUPS["returns"]
        or column in features.FEATURE_GROUPS["rsi"]
    ]
    assert columns == expected
    assert len(columns) == len(set(columns))


def test_compute_indicators_none_returns_empty_frame():
    result = features.compute_indicators(None)

    assert result.empty
    assert list(result.columns) == features.FEATURE_COLUMNS


def test_compute_indicators_empty_frame_returns_empty_frame():
    result = features.compute_indicators(pd.DataFrame())

    assert result.empty
    assert list(result.columns) == features.FEATURE_COLUMNS
