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


def test_compute_indicators_short_history_drops_all_rows():
    # Less than 50 rows of history should result in an empty DataFrame after dropna()
    df = pd.DataFrame(
        {
            "Close": [100.0 + i for i in range(10)],
            "Volume": [1000 + i * 10 for i in range(10)],
        }
    )
    result = features.compute_indicators(df)
    assert result.empty
    assert list(result.columns) == features.FEATURE_COLUMNS


def test_compute_indicators_constant_series():
    # Constant price and volume series over 60 rows.
    # Note: volatility of constant series is 0.0 or NaN, and Bollinger %B has division by zero (bb_upper == bb_lower),
    # leading to NaN values which are dropped by dropna(). That's why result is empty.
    df = pd.DataFrame(
        {
            "Close": [100.0] * 60,
            "Volume": [5000.0] * 60,
        }
    )
    result = features.compute_indicators(df)
    assert result.empty
    assert list(result.columns) == features.FEATURE_COLUMNS


def test_compute_indicators_missing_values_and_zeros():
    # DataFrame with some NaNs and zero prices/volumes
    closes = [100.0 + (i if i % 5 != 0 else 0) for i in range(70)]
    closes[12] = float("nan")
    volumes = [1000.0 + i * 5 for i in range(70)]
    volumes[25] = 0.0  # test zero volume division / replacement
    df = pd.DataFrame(
        {
            "Close": closes,
            "Volume": volumes,
        }
    )
    result = features.compute_indicators(df)
    assert list(result.columns) == features.FEATURE_COLUMNS


def test_make_feature_vector_edge_cases():
    # Test short history with make_feature_vector
    df_short = pd.DataFrame(
        {
            "Close": [100.0, 101.0],
            "Volume": [1000.0, 1100.0],
        }
    )
    vec, frame = features.make_feature_vector(df_short)
    assert vec == []
    assert frame is None

    # Test sufficient history with make_feature_vector
    df_long = pd.DataFrame(
        {
            "Close": [100.0 + i * 0.1 for i in range(60)],
            "Volume": [1000.0 + i for i in range(60)],
        }
    )
    vec, frame = features.make_feature_vector(df_long)
    assert len(vec) == len(features.FEATURE_COLUMNS)
    assert frame is not None
    assert not frame.empty
