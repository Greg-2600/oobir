"""Tests for ml/model.py covering model construction, fit and predict helpers on
tiny synthetic data, invalid or empty inputs, and save and load round trips using
tmp_path, with fixed random seeds and no network.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml import model


def test_model_construction_and_defaults():
    # Test normalize_model_name, estimator_factory, build_estimator, default_estimator, fast_estimator
    assert model.normalize_model_name(None) == model.DEFAULT_MODEL
    assert model.normalize_model_name("unknown") == model.DEFAULT_MODEL
    assert model.normalize_model_name("random_forest") == "random_forest"
    assert model.normalize_model_name("extra_trees") == "extra_trees"
    assert model.normalize_model_name("logistic") == "logistic"
    assert model.normalize_model_name("hist_gbm") == "hist_gbm"

    for name in model.MODEL_SPECS:
        factory = model.estimator_factory(name)
        assert callable(factory)
        est = model.build_estimator(name)
        assert est is not None

    default_est = model.default_estimator()
    assert default_est is not None

    fast_est = model.fast_estimator()
    assert fast_est is not None
    assert fast_est.max_iter == 80


def test_fit_and_predict_on_tiny_synthetic_data():
    np.random.seed(42)
    # Tiny synthetic frame with 2 features and target classes
    df = pd.DataFrame(
        {
            "ret_1": [0.01, -0.02, 0.03, -0.01, 0.02, -0.03, 0.01, 0.0, 0.02, -0.01],
            "ret_5": [0.05, -0.04, 0.08, -0.02, 0.04, -0.06, 0.02, 0.01, 0.03, -0.02],
            "target": [
                "UP",
                "DOWN",
                "UP",
                "DOWN",
                "UP",
                "DOWN",
                "UP",
                "FLAT",
                "UP",
                "DOWN",
            ],
        }
    )

    for model_name in ["hist_gbm", "random_forest", "extra_trees", "logistic"]:
        predictor = model.train_on_frame(
            df,
            horizon=1,
            model_name=model_name,
            feature_columns=["ret_1", "ret_5"],
        )
        assert isinstance(predictor, model.Predictor)
        assert predictor.feature_names == ["ret_1", "ret_5"]
        assert len(predictor.classes) > 0

        # Predict vector (list)
        vec = [0.01, 0.02]
        probs = predictor.predict_proba(vec)
        assert isinstance(probs, dict)
        assert all(isinstance(p, float) for p in probs.values())
        assert set(probs.keys()) == set(predictor.classes)

        direction = predictor.predict_direction(vec)
        assert direction in predictor.classes

        # Predict DataFrame
        df_vec = pd.DataFrame([vec], columns=predictor.feature_names)
        probs_df = predictor.predict_proba(df_vec)
        assert isinstance(probs_df, dict)
        direction_df = predictor.predict_direction(df_vec)
        assert direction_df in predictor.classes

        # Confidence & importance
        conf = model.Predictor.confidence(0.7, 0.2, 0.1)
        assert conf in ["HIGH", "MEDIUM", "LOW"]
        conf_low = model.Predictor.confidence(0.0, 0.0, 0.0)
        assert conf_low == "LOW"

        importances = model.Predictor.feature_importance(predictor, top_n=2)
        assert isinstance(importances, list)


def test_invalid_or_empty_inputs():
    np.random.seed(42)
    df = pd.DataFrame(
        {
            "ret_1": [0.01, -0.02, 0.03, -0.01],
            "target": ["UP", "DOWN", "UP", "DOWN"],
        }
    )
    predictor = model.train_on_frame(df, feature_columns=["ret_1"])

    # Feature vector length mismatch (list of wrong length)
    with pytest.raises(ValueError, match="Expected 1 features"):
        predictor.predict_proba([0.01, 0.02])


def test_save_and_load_round_trip(tmp_path):
    np.random.seed(42)
    df = pd.DataFrame(
        {
            "ret_1": [0.01, -0.02, 0.03, -0.01],
            "target": ["UP", "DOWN", "UP", "DOWN"],
        }
    )
    predictor = model.train_on_frame(df, feature_columns=["ret_1"])

    model_file = tmp_path / "custom_model.joblib"
    saved_path = predictor.save(str(model_file))
    assert saved_path == str(model_file)
    assert model_file.exists()

    # Clear load cache to ensure we load from disk
    model.clear_load_cache()

    loaded_predictor = model.Predictor.load(str(model_file))
    assert isinstance(loaded_predictor, model.Predictor)
    assert loaded_predictor.feature_names == predictor.feature_names
    assert loaded_predictor.classes == predictor.classes

    # Test prediction with loaded predictor
    probs = loaded_predictor.predict_proba([0.01])
    assert isinstance(probs, dict)
    direction = loaded_predictor.predict_direction([0.01])
    assert direction in loaded_predictor.classes


def test_load_nonexistent_model(tmp_path):
    nonexistent = tmp_path / "does_not_exist.joblib"
    with pytest.raises(FileNotFoundError, match="No trained model"):
        model.Predictor.load(str(nonexistent))
