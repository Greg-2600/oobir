"""Offline edge-case tests for ml.explore.

Complements tests/test_ml.py and tests/test_ml_explore_coverage.py with
deterministic boundary coverage for the knob helpers and the explore
orchestrator: empty inputs, single-row frames, missing OHLCV columns, and
NaN values. Every fixture is built in memory; no database, network, or
yfinance access is performed.
"""

import math

import pandas as pd
import pytest

from ml import config, explore, model


def _frame(rows: int) -> pd.DataFrame:
    """Build a minimal deterministic Close/Volume frame."""
    return pd.DataFrame(
        {
            "Date": pd.date_range("2024-01-01", periods=rows, freq="D"),
            "Close": [100.0 + (i % 7) for i in range(rows)],
            "Volume": [1_000_000.0 + i for i in range(rows)],
        }
    )


# ---------------------------------------------------------------------------
# Metadata helpers: empty and single-entry tables
# ---------------------------------------------------------------------------


def test_available_models_empty_specs_returns_empty_list(monkeypatch):
    monkeypatch.setattr(model, "MODEL_SPECS", {})

    assert explore.available_models() == []


def test_available_feature_groups_empty_groups_returns_empty_list(monkeypatch):
    monkeypatch.setattr(explore, "FEATURE_GROUPS", {})

    assert explore.available_feature_groups() == []


def test_available_feature_groups_single_group_reports_count(monkeypatch):
    monkeypatch.setattr(explore, "FEATURE_GROUPS", {"only": ["feature_a"]})

    assert explore.available_feature_groups() == [
        {"name": "only", "columns": ["feature_a"], "count": 1}
    ]


def test_default_knobs_empty_feature_groups_reflects_empty(monkeypatch):
    monkeypatch.setattr(explore, "FEATURE_GROUPS", {})

    assert explore.default_knobs()["feature_groups"] == []


def test_default_knobs_returns_fresh_feature_groups_list(monkeypatch):
    monkeypatch.setattr(explore, "FEATURE_GROUPS", {"only": ["feature_a"]})

    knobs = explore.default_knobs()
    knobs["feature_groups"].append("mutated")

    assert explore.default_knobs()["feature_groups"] == ["only"]


# ---------------------------------------------------------------------------
# _clamp: None, non-numeric, NaN, and infinity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, 5),
        (7, 7),
        (1, 1),
        (60, 60),
        (-10, 1),
        (999, 60),
        (float("nan"), 60),
        (float("inf"), 60),
        (float("-inf"), 1),
        ("bad", 5),
        ("", 5),
        ([], 5),
        ({}, 5),
    ],
)
def test_clamp_edge_inputs(value, expected):
    # NaN comparisons are false, so Python's min/max resolve it to the high
    # bound; other non-numeric values raise and fall back to the default.
    assert explore._clamp(value, 1, 60, 5) == expected


# ---------------------------------------------------------------------------
# normalize_knobs: empty, missing keys, invalid groups, NaN, bad types
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, {}])
def test_normalize_knobs_empty_input_uses_defaults(raw):
    assert explore.normalize_knobs(raw) == explore.default_knobs()


def test_normalize_knobs_single_key_fills_missing_keys_from_defaults():
    knobs = explore.normalize_knobs({"horizon": 7})

    assert knobs["horizon"] == 7
    assert knobs["model_name"] == model.DEFAULT_MODEL
    assert knobs["margin"] == config.MARGIN
    assert knobs["feature_groups"] == list(explore.FEATURE_GROUPS.keys())
    assert knobs["folds"] == config.BACKTEST_FOLDS
    assert knobs["max_train"] == config.BACKTEST_MAX_TRAIN


@pytest.mark.parametrize("model_name", [None, "", "missing_model", 123])
def test_normalize_knobs_unknown_model_defaults(model_name):
    knobs = explore.normalize_knobs({"model_name": model_name})

    assert knobs["model_name"] == model.DEFAULT_MODEL


@pytest.mark.parametrize(
    "groups",
    [None, "", " , ", [], ["unknown"], 123, {"returns": True}, ("returns",)],
)
def test_normalize_knobs_empty_or_invalid_feature_groups_defaults_all(groups):
    knobs = explore.normalize_knobs({"feature_groups": groups})

    assert knobs["feature_groups"] == list(explore.FEATURE_GROUPS.keys())


@pytest.mark.parametrize(
    ("groups", "expected"),
    [
        ("returns", ["returns"]),
        ("returns,rsi", ["returns", "rsi"]),
        ("returns,unknown", ["returns"]),
        (["returns"], ["returns"]),
        (["unknown", "rsi"], ["rsi"]),
    ],
)
def test_normalize_knobs_filters_feature_groups(groups, expected):
    knobs = explore.normalize_knobs({"feature_groups": groups})

    assert knobs["feature_groups"] == expected


@pytest.mark.parametrize(
    ("key", "default"),
    [
        ("horizon", config.HORIZON_DAYS),
        ("margin", config.MARGIN),
        ("folds", config.BACKTEST_FOLDS),
        ("max_train", config.BACKTEST_MAX_TRAIN),
    ],
)
def test_normalize_knobs_invalid_numeric_uses_default(key, default):
    knobs = explore.normalize_knobs({key: "not-a-number"})

    assert knobs[key] == default


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("horizon", explore.HORIZON_MAX),
        ("margin", explore.MARGIN_MAX),
        ("folds", explore.FOLDS_MAX),
        ("max_train", explore.MAX_TRAIN_MAX),
    ],
)
def test_normalize_knobs_nan_clamps_to_upper_bound(key, expected):
    knobs = explore.normalize_knobs({key: float("nan")})

    assert knobs[key] == expected


# ---------------------------------------------------------------------------
# explore: empty, single-row, missing-column, and NaN inputs
# ---------------------------------------------------------------------------


def test_explore_empty_dataframe_raises_insufficient_history():
    with pytest.raises(ValueError, match="Insufficient history"):
        explore.explore(pd.DataFrame(), {"horizon": 5})


def test_explore_single_row_dataframe_raises_insufficient_history():
    with pytest.raises(ValueError, match="Insufficient history"):
        explore.explore(_frame(1), {"horizon": 5})


def test_explore_none_payload_raises_insufficient_history():
    with pytest.raises(ValueError, match="Insufficient history"):
        explore.explore(None, {"horizon": 5})


def test_explore_empty_dict_payload_raises_insufficient_history():
    with pytest.raises(ValueError, match="Insufficient history"):
        explore.explore({}, {"horizon": 5})


def test_explore_single_row_payload_raises_insufficient_history(monkeypatch):
    monkeypatch.setattr(explore.dataset, "payload_to_frame", lambda _payload: _frame(1))

    with pytest.raises(ValueError, match="Insufficient history"):
        explore.explore({"data": []}, {"horizon": 5})


def test_explore_missing_close_column_raises_key_error(monkeypatch):
    monkeypatch.setattr(config, "MIN_HISTORY", 3)
    frame = pd.DataFrame({"Volume": [1.0, 2.0, 3.0]})

    with pytest.raises(KeyError, match="Close"):
        explore.explore(frame, {"horizon": 1})


def test_explore_missing_volume_column_raises_key_error(monkeypatch):
    monkeypatch.setattr(config, "MIN_HISTORY", 3)
    frame = pd.DataFrame({"Close": [100.0, 101.0, 102.0]})

    with pytest.raises(KeyError, match="Volume"):
        explore.explore(frame, {"horizon": 1})


def test_explore_nan_close_column_raises_no_labelled_rows(monkeypatch):
    monkeypatch.setattr(config, "MIN_HISTORY", 3)
    frame = pd.DataFrame(
        {
            "Close": [math.nan, math.nan, math.nan],
            "Volume": [1_000_000.0, 1_000_001.0, 1_000_002.0],
        }
    )

    with pytest.raises(ValueError, match="No labelled rows"):
        explore.explore(frame, {"horizon": 1})


def test_explore_nan_volume_column_raises_no_labelled_rows(monkeypatch):
    monkeypatch.setattr(config, "MIN_HISTORY", 3)
    frame = pd.DataFrame(
        {
            "Close": [100.0, 101.0, 102.0],
            "Volume": [math.nan, math.nan, math.nan],
        }
    )

    with pytest.raises(ValueError, match="No labelled rows"):
        explore.explore(frame, {"horizon": 1})
