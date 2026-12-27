"""Offline edge-case tests for ml.labels.

Complements tests/test_ml_labels_coverage.py (feature-column selection) and
tests/test_ml.py (class presence on noisy synthetic data) with deterministic
boundary and empty/missing-input cases: empty frames, single-row and short
series, missing columns, non-numeric values, exact margin boundaries,
zero-margin and degenerate negative-margin behavior, zero/unresolvable
horizons, and non-finite feature rows.
"""

import numpy as np
import pandas as pd
import pytest

from ml import config, features, labels


def _price_frame(closes):
    """Build a minimal Close/Volume frame with a Date column."""
    days = len(closes)
    return pd.DataFrame(
        {
            "Date": pd.date_range("2024-01-01", periods=days, freq="D"),
            "Close": [float(c) for c in closes],
            "Volume": [1_000_000.0 + i for i in range(days)],
        }
    )


def _trend_frame(days=70):
    """Gently rising OHLCV-lite frame long enough for the indicator warm-up."""
    return _price_frame([100.0 + 0.1 * i for i in range(days)])


# ---------------------------------------------------------------------------
# label_forward_returns: empty and malformed inputs
# ---------------------------------------------------------------------------


def test_label_forward_returns_empty_frame_returns_empty_series():
    result = labels.label_forward_returns(pd.DataFrame({"Close": []}), horizon=1)

    assert result.empty
    assert len(result) == 0


def test_label_forward_returns_missing_close_column_raises_key_error():
    with pytest.raises(KeyError):
        labels.label_forward_returns(pd.DataFrame({"Open": [1.0, 2.0, 3.0]}), horizon=1)


def test_label_forward_returns_non_numeric_close_raises_value_error():
    with pytest.raises(ValueError):
        labels.label_forward_returns(
            pd.DataFrame({"Close": ["100.0", "not-a-price"]}), horizon=1
        )


# ---------------------------------------------------------------------------
# label_forward_returns: single-row series
# ---------------------------------------------------------------------------


def test_label_forward_returns_single_row_is_unlabelled():
    result = labels.label_forward_returns(_price_frame([100.0]), horizon=1)

    # A single row has no future close, so it stays unlabelled but the index
    # is preserved for downstream concat.
    assert len(result) == 1
    assert pd.isna(result.iloc[0])


# ---------------------------------------------------------------------------
# label_forward_returns: interior NaN and missing future values
# ---------------------------------------------------------------------------


def test_label_forward_returns_nan_future_close_yields_no_label():
    # Row 0's future close (row 1) is NaN and row 1's own close is NaN.
    closes = [100.0, float("nan"), 90.0]
    result = labels.label_forward_returns(_price_frame(closes), horizon=1, margin=0.0)

    assert result.iloc[0] is None or pd.isna(result.iloc[0])
    assert pd.isna(result.iloc[1])
    # Row 2 has no future close either, but rows without NaN inputs still
    # keep a deterministic unlabelled value.
    assert pd.isna(result.iloc[2])


def test_label_forward_returns_nan_close_with_wide_margin_yields_no_label():
    # Even a return large enough to be UP (121/100 - 1 = 0.21) is unreachable
    # when an interior NaN breaks the horizon comparison.
    closes = [100.0, float("nan"), 121.0]
    result = labels.label_forward_returns(_price_frame(closes), horizon=1, margin=0.25)

    assert all(pd.isna(value) for value in result)


# ---------------------------------------------------------------------------
# label_forward_returns: margin boundaries
# ---------------------------------------------------------------------------


def test_label_forward_returns_margin_boundaries_are_inclusive_flat():
    # Returns exactly at +/- margin stay FLAT; just outside become UP/DOWN.
    # Closes chosen so forward returns are exactly +0.25, +0.26, 0.0, -0.25,
    # and -0.30 for margin=0.25.
    closes = [100.0, 125.0, 157.5, 157.5, 118.125, 82.6875]
    result = labels.label_forward_returns(_price_frame(closes), horizon=1, margin=0.25)

    assert result.iloc[:5].tolist() == ["FLAT", "UP", "FLAT", "FLAT", "DOWN"]
    # The final row has no future close at horizon=1.
    assert pd.isna(result.iloc[5])


def test_label_forward_returns_zero_margin_counts_exact_zero_as_down():
    # With no dead-band, a zero forward return is DOWN, never FLAT.
    closes = [100.0, 100.0, 90.0, 99.0]
    result = labels.label_forward_returns(_price_frame(closes), horizon=1, margin=0.0)

    assert result.iloc[:3].tolist() == ["DOWN", "DOWN", "UP"]
    assert "FLAT" not in set(result.dropna())


def test_label_forward_returns_nan_close_yields_no_label():
    closes = [100.0, float("nan"), 110.0]
    result = labels.label_forward_returns(_price_frame(closes), horizon=1, margin=0.0)

    assert all(pd.isna(value) for value in result)


def test_label_forward_returns_horizon_beyond_history_leaves_all_rows_unlabelled():
    closes = [100.0, 101.0, 102.0]
    result = labels.label_forward_returns(_price_frame(closes), horizon=10, margin=0.0)

    assert all(pd.isna(value) for value in result)


def test_label_forward_returns_zero_horizon_compares_close_to_itself():
    # horizon=0 shifts by zero rows, so every forward return is exactly 0.
    # With a dead-band all rows are FLAT; without one the exact-zero rule
    # labels them DOWN (never FLAT).
    closes = [100.0, 110.0, 90.0]
    frame = _price_frame(closes)

    banded = labels.label_forward_returns(frame, horizon=0, margin=0.25)
    assert banded.tolist() == ["FLAT", "FLAT", "FLAT"]

    dead_band = labels.label_forward_returns(frame, horizon=0, margin=0.0)
    assert dead_band.tolist() == ["DOWN", "DOWN", "DOWN"]


def test_label_forward_returns_negative_margin_collapses_to_down():
    # A negative margin makes the UP and DOWN bands overlap; the DOWN
    # assignment is applied last, so every resolvable row is DOWN and no
    # row is FLAT.
    closes = [100.0, 105.0, 95.0, 100.0, 99.0]
    result = labels.label_forward_returns(_price_frame(closes), horizon=1, margin=-0.1)

    assert result.iloc[:4].tolist() == ["DOWN"] * 4
    assert pd.isna(result.iloc[4])
    assert "FLAT" not in set(result.dropna())


# ---------------------------------------------------------------------------
# label_forward_returns: configuration defaults vs explicit arguments
# ---------------------------------------------------------------------------


def test_label_forward_returns_uses_config_defaults_when_none(monkeypatch):
    monkeypatch.setattr(config, "HORIZON_DAYS", 2)
    monkeypatch.setattr(config, "MARGIN", 0.0)
    closes = [100.0, 110.0, 121.0]

    result = labels.label_forward_returns(_price_frame(closes))

    # 121/100 - 1 = 0.21 > 0 at horizon 2; later rows have no future close.
    assert result.iloc[0] == "UP"
    assert pd.isna(result.iloc[1])
    assert pd.isna(result.iloc[2])


def test_label_forward_returns_explicit_args_override_config(monkeypatch):
    monkeypatch.setattr(config, "HORIZON_DAYS", 5)
    monkeypatch.setattr(config, "MARGIN", 0.5)
    closes = [100.0, 121.0, 110.0]

    result = labels.label_forward_returns(_price_frame(closes), horizon=1, margin=0.2)

    # Row 0's forward return is 121/100 - 1 = 0.21, just outside the explicit
    # 0.2 margin; row 1's is 110/121 - 1 = -0.09, inside the flat band. If the
    # patched config values (horizon=5, margin=0.5) leaked in, every row would
    # be unlabelled.
    assert result.iloc[0] == "UP"
    assert result.iloc[1] == "FLAT"
    assert pd.isna(result.iloc[2])


# ---------------------------------------------------------------------------
# build_labelled_frame: empty, short, and unresolvable inputs
# ---------------------------------------------------------------------------


def test_build_labelled_frame_empty_input_returns_empty_frame():
    assert labels.build_labelled_frame(pd.DataFrame()).empty


def test_build_labelled_frame_short_history_returns_empty_frame():
    frame = _price_frame([100.0 + i for i in range(10)])

    assert labels.build_labelled_frame(frame, horizon=1).empty


def test_build_labelled_frame_single_row_returns_empty_frame():
    # Indicator warm-up cannot produce a feature row from one close, so the
    # frame is empty before any labelling happens.
    assert labels.build_labelled_frame(_price_frame([100.0]), horizon=1).empty


def test_build_labelled_frame_horizon_beyond_history_drops_every_row():
    days = 60
    frame = labels.build_labelled_frame(_trend_frame(days), horizon=days + 1)

    assert frame.empty
    # The output schema is preserved even when no row can be labelled.
    assert "target" in frame.columns
    assert "Date" in frame.columns


def test_build_labelled_frame_drops_rows_without_resolvable_target():
    days = 70
    frame = labels.build_labelled_frame(_trend_frame(days), horizon=5, margin=0.0)

    assert not frame.empty
    assert frame["target"].notna().all()
    assert set(frame["target"]) <= {"UP", "DOWN"}
    # The last `horizon` rows have no future close and must be dropped.
    assert (frame.index < days - 5).all()


def test_build_labelled_frame_without_date_column_uses_row_index():
    days = 70
    df = _trend_frame(days).drop(columns=["Date"])

    frame = labels.build_labelled_frame(df, horizon=1, margin=0.0)

    assert not frame.empty
    assert frame["Date"].tolist() == frame.index.tolist()


def test_build_labelled_frame_drops_non_finite_feature_rows(monkeypatch):
    days = 70
    df = _trend_frame(days)
    feature_frame = pd.DataFrame(
        {
            "ret_1": [0.01] * days,
            "volatility_10": [0.1] * days,
        },
        index=df.index,
    )
    feature_frame.loc[feature_frame.index[0], "volatility_10"] = np.inf
    monkeypatch.setattr(
        labels, "compute_feature_rows", lambda price, cols: feature_frame
    )

    frame = labels.build_labelled_frame(df, horizon=1, margin=0.0)

    # Row 0 is dropped for its infinite feature; the last row for its
    # unresolvable target.
    assert len(frame) == days - 2
    assert np.isfinite(frame[["ret_1", "volatility_10"]].to_numpy()).all()


# ---------------------------------------------------------------------------
# compute_feature_rows: empty inputs
# ---------------------------------------------------------------------------


def test_compute_feature_rows_empty_frame_returns_empty_feature_frame():
    rows = labels.compute_feature_rows(pd.DataFrame())

    assert rows.empty
    assert list(rows.columns) == features.FEATURE_COLUMNS


def test_compute_feature_rows_empty_group_list_selects_every_feature():
    rows = labels.compute_feature_rows(_trend_frame(), feature_columns=[])

    assert not rows.empty
    assert list(rows.columns) == features.FEATURE_COLUMNS
