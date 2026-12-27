"""Deterministic offline unit tests for ml.config.

Complements tests/test_ml.py (basic constant types) and
tests/test_ml_limits.py (MAX_CONCURRENT and the concurrency guard) with
exhaustive coverage of every setting: shipped defaults, environment
overrides applied via monkeypatch, invalid or blank values falling back to
defaults, and boundary values (clamping, passthrough, and exact ENABLE
matching). No network or database access: values are read from the process
environment only, and ml.config is reloaded with a restored environment
after each test.
"""

import importlib
import math
import os

import pytest

from ml import config

# Every OOOBIR_ML_* variable ml.config reads, so tests can clear stray
# values before asserting defaults or applying their own overrides.
ENV_KEYS = (
    "OOOBIR_ML_HORIZON",
    "OOOBIR_ML_MARGIN",
    "OOOBIR_ML_WINDOW",
    "OOOBIR_ML_MIN_HISTORY",
    "OOOBIR_ML_MODEL_DIR",
    "OOOBIR_ML_ENABLE",
    "OOOBIR_ML_BT_MIN_TRAIN",
    "OOOBIR_ML_BT_FOLDS",
    "OOOBIR_ML_BT_MAX_TRAIN",
    "OOOBIR_ML_MAX_CONCURRENT",
)

# (attribute, env var, default) for every integer setting.
INT_SETTINGS = (
    ("HORIZON_DAYS", "OOOBIR_ML_HORIZON", 5),
    ("WINDOW", "OOOBIR_ML_WINDOW", 250),
    ("MIN_HISTORY", "OOOBIR_ML_MIN_HISTORY", 120),
    ("BACKTEST_MIN_TRAIN", "OOOBIR_ML_BT_MIN_TRAIN", 60),
    ("BACKTEST_FOLDS", "OOOBIR_ML_BT_FOLDS", 3),
    ("BACKTEST_MAX_TRAIN", "OOOBIR_ML_BT_MAX_TRAIN", 200),
)


@pytest.fixture
def reload_config(monkeypatch):
    """Yield a loader that resets the environment, applies overrides, reloads.

    The snapshot is restored and ml.config reloaded after each test so no
    patched value leaks into other tests in the session.
    """
    saved_env = dict(os.environ)

    def reload_with(**overrides):
        for key in ENV_KEYS:
            monkeypatch.delenv(key, raising=False)
        for key, value in overrides.items():
            monkeypatch.setenv(key, value)
        importlib.reload(config)

    yield reload_with
    os.environ.clear()
    os.environ.update(saved_env)
    importlib.reload(config)


# ---------------------------------------------------------------------------
# Defaults (no OOOBIR_ML_* variables set)
# ---------------------------------------------------------------------------


def test_defaults_when_env_missing(reload_config):
    reload_config()

    assert config.HORIZON_DAYS == 5
    assert config.MARGIN == 0.0
    assert config.WINDOW == 250
    assert config.MIN_HISTORY == 120
    assert config.BACKTEST_MIN_TRAIN == 60
    assert config.BACKTEST_FOLDS == 3
    assert config.BACKTEST_MAX_TRAIN == 200
    assert config.MAX_CONCURRENT == 1
    assert config.ENABLE is False
    assert config.MODEL_DIR == os.path.join(os.getcwd(), "models")


def test_identity_constants_are_not_environment_configurable(reload_config):
    reload_config(OOOBIR_ML_MODEL_DIR="/somewhere/else")

    # These are pinned in code and must not follow the environment.
    assert config.MODEL_VERSION == "1.0.0"
    assert config.DIRECTIONS == ("UP", "FLAT", "DOWN")


# ---------------------------------------------------------------------------
# Environment overrides via monkeypatch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("attr", "env_var", "_default"), INT_SETTINGS, ids=[row[1] for row in INT_SETTINGS]
)
def test_integer_setting_override(reload_config, attr, env_var, _default):
    reload_config(**{env_var: str(_default + 7)})

    assert getattr(config, attr) == _default + 7


def test_float_setting_override(reload_config):
    reload_config(OOOBIR_ML_MARGIN="0.25")

    assert config.MARGIN == 0.25
    assert isinstance(config.MARGIN, float)


def test_negative_and_zero_float_override(reload_config):
    reload_config(OOOBIR_ML_MARGIN="-0.5")

    assert config.MARGIN == -0.5


def test_enable_true_only_for_literal_one(reload_config):
    reload_config(OOOBIR_ML_ENABLE="1")

    assert config.ENABLE is True


@pytest.mark.parametrize("raw", ["0", "", "true", "yes", "on", "2", "01", " 1", "1 "])
def test_enable_false_for_anything_but_literal_one(reload_config, raw):
    reload_config(OOOBIR_ML_ENABLE=raw)

    assert config.ENABLE is False


def test_model_dir_override_is_used_verbatim(reload_config):
    reload_config(OOOBIR_ML_MODEL_DIR="/tmp/custom-models")

    assert config.MODEL_DIR == "/tmp/custom-models"


# ---------------------------------------------------------------------------
# Invalid or blank values fall back to defaults
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw", ["not_a_number", "", "   ", "3.5", "1e2", "0x2", "abc def", "None"]
)
@pytest.mark.parametrize(
    ("attr", "env_var", "default"),
    INT_SETTINGS,
    ids=[row[1] for row in INT_SETTINGS],
)
def test_integer_setting_invalid_value_keeps_default(
    reload_config, attr, env_var, default, raw
):
    reload_config(**{env_var: raw})

    assert getattr(config, attr) == default


@pytest.mark.parametrize("raw", ["not_a_float", "", "   ", "0.25x", "1,5", "None"])
def test_float_setting_invalid_value_keeps_default(reload_config, raw):
    reload_config(OOOBIR_ML_MARGIN=raw)

    assert config.MARGIN == 0.0


@pytest.mark.parametrize("raw", ["not_a_number", "", "   ", "0x1", "1e2", "None", "-"])
def test_max_concurrent_invalid_value_keeps_default(reload_config, raw):
    reload_config(OOOBIR_ML_MAX_CONCURRENT=raw)

    assert config.MAX_CONCURRENT == 1


def test_env_int_blank_and_invalid_direct_call(reload_config):
    reload_config()

    for raw in ("", "   ", "junk", "1.5", "1e2", "0x2"):
        os.environ["OOOBIR_ML_TEST_INT"] = raw
        assert config._env_int("OOOBIR_ML_TEST_INT", 42) == 42
    del os.environ["OOOBIR_ML_TEST_INT"]
    assert config._env_int("OOOBIR_ML_TEST_INT", 42) == 42


def test_env_float_blank_and_invalid_direct_call(reload_config):
    reload_config()

    for raw in ("", "   ", "junk", "0.5.5", "1,5"):
        os.environ["OOOBIR_ML_TEST_FLOAT"] = raw
        assert config._env_float("OOOBIR_ML_TEST_FLOAT", 0.75) == 0.75
    del os.environ["OOOBIR_ML_TEST_FLOAT"]
    assert config._env_float("OOOBIR_ML_TEST_FLOAT", 0.75) == 0.75


def test_env_helpers_accept_padded_and_signed_values(reload_config):
    reload_config()

    os.environ["OOOBIR_ML_TEST_INT"] = "  +7  "
    assert config._env_int("OOOBIR_ML_TEST_INT", 0) == 7
    os.environ["OOOBIR_ML_TEST_FLOAT"] = " -1.5e2 "
    assert config._env_float("OOOBIR_ML_TEST_FLOAT", 0.0) == -150.0


# ---------------------------------------------------------------------------
# Boundary values
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("0", 1), ("-1", 1), ("-100", 1), ("1", 1), ("2", 2), ("64", 64)],
)
def test_max_concurrent_is_clamped_to_at_least_one(reload_config, raw, expected):
    reload_config(OOOBIR_ML_MAX_CONCURRENT=raw)

    assert config.MAX_CONCURRENT == expected


@pytest.mark.parametrize(
    ("attr", "env_var", "default"),
    INT_SETTINGS,
    ids=[row[1] for row in INT_SETTINGS],
)
def test_other_integer_settings_do_not_clamp(reload_config, attr, env_var, default):
    # Characterization: only MAX_CONCURRENT is clamped; other integer
    # settings pass any parsed value through, including zero and negatives.
    reload_config(**{env_var: "-5"})

    assert getattr(config, attr) == -5
    reload_config(**{env_var: "0"})
    assert getattr(config, attr) == 0


def test_integer_settings_accept_large_values(reload_config):
    # Python ints are unbounded; the config layer must not truncate.
    big = "9223372036854775808"
    reload_config(OOOBIR_ML_WINDOW=big)

    assert config.WINDOW == int(big)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0.0", 0.0),
        ("1e-300", 1e-300),
        ("-0.0", -0.0),
        ("inf", math.inf),
    ],
)
def test_float_setting_boundary_values_parse(reload_config, raw, expected):
    reload_config(OOOBIR_ML_MARGIN=raw)

    assert config.MARGIN == expected


def test_float_setting_nan_override_parses_to_nan(reload_config):
    reload_config(OOOBIR_ML_MARGIN="nan")

    assert math.isnan(config.MARGIN)
