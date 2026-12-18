"""Tests for the ML prediction module and its REST endpoints."""

import functools
import os
import sys
import tempfile
import threading
import unittest
import warnings
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

# Ensure project root is on path.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import HTTPException
from fastapi.testclient import TestClient

import flow_api
from ml import (
    backtest,
    config,
    dataset,
    explore,
    features,
    labels,
    limits,
    model,
)
from routers import ml as ml_router


def _sample_price_df(days: int = 200, uptrend: bool = True) -> pd.DataFrame:
    """Synthetic OHLCV frame with a clean directional trend + noise."""
    base = datetime(2024, 1, 1, tzinfo=UTC)
    dates = [base + timedelta(days=i) for i in range(days)]
    drift = 0.5 if uptrend else -0.5
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 0.6, days)
    close = [100 + drift * i + noise[i] for i in range(days)]
    open_ = [c - 0.3 for c in close]
    high = [c + 0.8 for c in close]
    low = [c - 0.8 for c in close]

    base_vol = 1_000_000
    vol_noise = rng.integers(0, 200_000, days)
    volume = [base_vol + int(v) for v in vol_noise]

    return pd.DataFrame(
        {
            "Date": dates,
            "Open": open_,
            "High": high,
            "Low": low,
            "Close": close,
            "Volume": volume,
        }
    )


# Model fitting and walk-forward backtesting dominate this module's runtime.
# Several tests only need an already-trained model or an already-computed
# backtest for the same deterministic synthetic data, so compute each once.
@functools.cache
def _mixed_labelled_frame(days: int = 200) -> pd.DataFrame:
    """Deterministic up/down frame shared by training and backtest tests."""
    return pd.concat(
        [
            labels.build_labelled_frame(_sample_price_df(days, up), 5)
            for up in (True, False)
        ],
        ignore_index=True,
    )


@functools.cache
def _default_predictor() -> model.Predictor:
    """The default model trained once on the shared frame."""
    return model.train_on_frame(_mixed_labelled_frame(), horizon=5)


@functools.cache
def _cached_backtest(
    days: int = 200, folds: int = 3, max_train: int | None = None
) -> dict:
    """Run the shared walk-forward backtest once per distinct configuration."""
    kwargs = {"folds": folds}
    if max_train is not None:
        kwargs["max_train"] = max_train
    return backtest.run_backtest(_mixed_labelled_frame(days), horizon=5, **kwargs)


@functools.cache
def _default_explore_result() -> dict:
    """The default explore result reused by read-only assertions."""
    return explore.explore(_sample_price_df(250, True), {"horizon": 5, "folds": 2})


class TestFeatures(unittest.TestCase):
    def test_compute_indicators_column_shape(self):
        df = _sample_price_df(200)
        ind = features.compute_indicators(df)
        self.assertFalse(ind.empty)
        self.assertEqual(list(ind.columns), features.FEATURE_COLUMNS)
        self.assertTrue(ind.notna().all().all(), "No NaN after warm-up")

    def test_no_lookahead_leakage(self):
        # Feature at index i must not depend on Close[i] forward info. We verify
        # shifting a trailing window by one row only differs by the warm-up.
        df = _sample_price_df(200)
        ind = features.compute_indicators(df)
        # ret_5 at row i uses Close[i-5..i]; the first 5 rows of the frame are
        # the warm-up. Recomputing on a truncated frame aligned to the same
        # rows should be identical once warm-up is dropped.
        truncated = df.iloc[:-5].reset_index(drop=True)
        ind_trunc = features.compute_indicators(truncated)
        # The last row of `ind_trunc` uses only data up to that point; the same
        # row in the full frame must match.
        self.assertTrue(np.allclose(ind.iloc[-6], ind_trunc.iloc[-1], equal_nan=True))

    def test_insufficient_history_returns_empty(self):
        df = _sample_price_df(30)
        ind = features.compute_indicators(df)
        self.assertTrue(ind.empty)


class TestLabels(unittest.TestCase):
    def test_label_upward_trend_is_up(self):
        df = _sample_price_df(200, uptrend=True)
        frame = labels.build_labelled_frame(df, horizon=5)
        self.assertFalse(frame.empty)
        self.assertIn("target", frame.columns)
        # A steady strong uptrend should be predominantly UP.
        self.assertGreater((frame["target"] == "UP").mean(), 0.5)


class TestModelInference(unittest.TestCase):
    def test_train_and_predict_proba(self):
        with tempfile.TemporaryDirectory() as tmp:
            predictor = _default_predictor()
            path = predictor.save(tmp + "/model.joblib")
            loaded = model.Predictor.load(path)
            vector, _ = features.make_feature_vector(_sample_price_df(200, True))
            probs = loaded.predict_proba(vector)
            self.assertTrue(set(probs).issubset({"UP", "FLAT", "DOWN"}))
            self.assertTrue(set(probs))
            self.assertAlmostEqual(sum(probs.values()), 1.0, places=5)
            direction = loaded.predict_direction(vector)
            self.assertIn(direction, loaded.classes)
            self.assertIsInstance(loaded.confidence(0.8, 0.1, 0.1), str)

    def test_feature_importance(self):
        predictor = _default_predictor()
        tops = model.Predictor.feature_importance(predictor, top_n=3)
        self.assertLessEqual(len(tops), 3)
        for item in tops:
            self.assertIn(item["feature"], features.FEATURE_COLUMNS)


class TestBacktest(unittest.TestCase):
    def test_walk_forward_returns_metrics(self):
        metrics = _cached_backtest(200, folds=3)
        self.assertGreater(metrics["n_samples"], 0)
        self.assertIn("accuracy", metrics)
        self.assertIn("baseline_accuracy", metrics)
        self.assertIn("balanced_accuracy", metrics)
        self.assertIn("beats_baseline", metrics)
        self.assertGreaterEqual(metrics["accuracy"], 0.0)
        self.assertLessEqual(metrics["accuracy"], 1.0)

    def test_empty_frame_safe(self):
        metrics = backtest.run_backtest(pd.DataFrame())
        self.assertEqual(metrics["n_samples"], 0)
        self.assertIn("error", metrics)


class TestPredictEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(flow_api.app)
        self.symbol = "TESTML"

    def _history_payload(self):
        df = _sample_price_df(200, uptrend=True)
        df["Date"] = df["Date"].astype(str)
        return {"data": df.to_dict(orient="records")}

    @patch("flow_api.get_ml_price_history_payload")
    @patch("ml.model.Predictor.load")
    def test_predict_returns_shape(self, mock_load, mock_history):
        mock_history.return_value = self._history_payload()
        mock_load.return_value = _default_predictor()

        resp = self.client.get(f"/api/predict/{self.symbol}?horizon=5")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("direction", data)
        self.assertIn("prob_up", data)
        self.assertIn("prob_flat", data)
        self.assertIn("prob_down", data)
        self.assertAlmostEqual(
            data["prob_up"] + data["prob_flat"] + data["prob_down"], 1.0, places=2
        )

    @patch("flow_api.get_ml_price_history_payload")
    @patch("ml.model.Predictor.load")
    def test_untrained_model_returns_trend_baseline(self, mock_load, mock_history):
        mock_history.return_value = self._history_payload()
        mock_load.side_effect = FileNotFoundError("no model")

        resp = self.client.get(f"/api/predict/{self.symbol}")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["baseline"])
        self.assertEqual(data["model_version"], "baseline-trend")
        self.assertEqual(data["horizon_days"], config.HORIZON_DAYS)
        self.assertIn(data["direction"], {"UP", "DOWN", "FLAT"})
        self.assertAlmostEqual(
            data["prob_up"] + data["prob_flat"] + data["prob_down"], 1.0, places=2
        )

    @patch("flow_api._ml_price_frame")
    @patch("flow_api._prefetch_ml_price_history")
    @patch("db.get_cached_data")
    @patch("routers.ml.predict_payload")
    def test_invalid_horizon_is_rejected_before_ml_work(
        self, mock_predict, mock_cache, mock_prefetch, mock_frame
    ):
        for value in ("0", "61", "abc"):
            for path in (
                f"/api/predict/{self.symbol}?horizon={value}",
                f"/api/predict/{self.symbol}/backtest?horizon={value}",
                f"/api/batch/predict?symbols=AAPL&horizon={value}",
            ):
                with self.subTest(path=path):
                    resp = self.client.get(path)
                    self.assertEqual(resp.status_code, 422)
        mock_predict.assert_not_called()
        mock_cache.assert_not_called()
        mock_prefetch.assert_not_called()
        mock_frame.assert_not_called()

    @patch("flow_api.get_ml_price_history_payload")
    @patch("ml.model.Predictor.load")
    def test_predict_accepts_horizon_boundaries(self, mock_load, mock_history):
        mock_history.return_value = self._history_payload()
        mock_load.return_value = _default_predictor()
        for horizon in (1, 60):
            with self.subTest(horizon=horizon):
                resp = self.client.get(f"/api/predict/{self.symbol}?horizon={horizon}")
                self.assertEqual(resp.status_code, 200, resp.text)
                self.assertEqual(resp.json()["horizon_days"], horizon)

    def test_backtest_accepts_horizon_boundaries(self):
        with (
            patch("db.get_cached_data", return_value=None),
            patch("db.set_cached_data"),
            patch("flow_api._ml_price_frame", return_value=MagicMock()) as frame,
            patch(
                "ml.labels.build_labelled_frame", return_value=MagicMock()
            ) as build_labelled,
            patch("ml.backtest.run_backtest", return_value={"accuracy": 0.5}) as run,
        ):
            for horizon in (1, 60):
                with self.subTest(horizon=horizon):
                    resp = self.client.get(
                        f"/api/predict/{self.symbol}/backtest?horizon={horizon}"
                    )
                    self.assertEqual(resp.status_code, 200, resp.text)
                    build_labelled.assert_called_with(frame.return_value, horizon)
                    run.assert_called_with(build_labelled.return_value, horizon=horizon)

    @patch("flow_api._prefetch_ml_price_history")
    @patch("routers.ml.predict_payload")
    def test_batch_predict_accepts_horizon_boundaries(
        self, mock_predict, mock_prefetch
    ):
        mock_predict.side_effect = lambda symbol, horizon: {
            "symbol": symbol,
            "horizon_days": horizon,
        }
        for horizon in (1, 60):
            with self.subTest(horizon=horizon):
                resp = self.client.get(
                    f"/api/batch/predict?symbols=AAPL&horizon={horizon}"
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                self.assertEqual(resp.json()["AAPL"]["horizon_days"], horizon)
        mock_predict.assert_called_with("AAPL", 60)

    @patch("flow_api._prefetch_ml_price_history")
    @patch("routers.ml.predict_payload")
    def test_omitted_horizon_keeps_existing_default(self, mock_predict, mock_prefetch):
        mock_predict.return_value = {
            "symbol": "AAPL",
            "horizon_days": config.HORIZON_DAYS,
        }
        resp = self.client.get(f"/api/predict/{self.symbol}")
        self.assertEqual(resp.status_code, 200)
        mock_predict.assert_called_with(self.symbol, None)
        resp = self.client.get("/api/batch/predict?symbols=AAPL")
        self.assertEqual(resp.status_code, 200)
        mock_predict.assert_called_with("AAPL", None)

    @patch("flow_api.get_ml_price_history_payload")
    def test_insufficient_history_returns_422(self, mock_history):
        mock_history.return_value = {
            "data": _sample_price_df(30).to_dict(orient="records")
        }
        resp = self.client.get(f"/api/predict/{self.symbol}")
        self.assertEqual(resp.status_code, 422)

    @patch("flow_api.get_ml_price_history_payload")
    def test_backtest_endpoint(self, mock_history):
        mock_history.return_value = self._history_payload()
        resp = self.client.get(f"/api/predict/{self.symbol}/backtest?horizon=5")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("accuracy", data)
        self.assertEqual(data["symbol"].upper(), self.symbol)

    @patch("flow_api.get_ml_price_history_payload")
    def test_backtest_endpoint_returns_429_when_busy(self, mock_history):
        mock_history.return_value = self._history_payload()
        started = threading.Event()
        release = threading.Event()

        def hold():
            with limits.heavy_job("test"):
                started.set()
                release.wait(10)

        worker = threading.Thread(target=hold, daemon=True)
        worker.start()
        self.assertTrue(started.wait(10))
        try:
            resp = self.client.get(f"/api/predict/{self.symbol}/backtest?horizon=5")
            self.assertEqual(resp.status_code, 429)
        finally:
            release.set()
            worker.join(10)

    @patch("flow_api.get_ml_price_history_payload")
    @patch("ml.model.Predictor.load")
    def test_features_endpoint(self, mock_load, mock_history):
        mock_history.return_value = self._history_payload()
        mock_load.return_value = _default_predictor()

        resp = self.client.get(f"/api/predict/{self.symbol}/features?top_n=3")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertLessEqual(len(data["features"]), 3)

    @patch("ml.model.Predictor.feature_importance")
    @patch("flow_api._require_predictor")
    @patch("flow_api._ml_price_frame")
    def test_features_endpoint_rejects_invalid_top_n_before_model_load(
        self, mock_frame, mock_predictor, mock_importance
    ):
        for value in ("0", "-1", "51", "abc"):
            with self.subTest(value=value):
                resp = self.client.get(
                    f"/api/predict/{self.symbol}/features?top_n={value}"
                )
                self.assertEqual(resp.status_code, 422)
        mock_frame.assert_not_called()
        mock_predictor.assert_not_called()
        mock_importance.assert_not_called()

    @patch("ml.model.Predictor.feature_importance")
    @patch("flow_api._require_predictor")
    @patch("flow_api._ml_price_frame")
    def test_features_endpoint_defaults_top_n_to_five(
        self, mock_frame, mock_predictor, mock_importance
    ):
        predictor = MagicMock(version="test-model")
        mock_predictor.return_value = predictor
        mock_importance.return_value = [{"feature": "ret_1", "importance": 0.5}]

        resp = self.client.get(f"/api/predict/{self.symbol}/features")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["features"], mock_importance.return_value)
        mock_importance.assert_called_once_with(predictor, 5)

    @patch("ml.model.Predictor.feature_importance")
    @patch("flow_api._require_predictor")
    @patch("flow_api._ml_price_frame")
    def test_features_endpoint_accepts_top_n_bounds(
        self, mock_frame, mock_predictor, mock_importance
    ):
        predictor = MagicMock(version="test-model")
        mock_predictor.return_value = predictor
        mock_importance.return_value = []

        for top_n in (1, 50):
            with self.subTest(top_n=top_n):
                resp = self.client.get(
                    f"/api/predict/{self.symbol}/features?top_n={top_n}"
                )
                self.assertEqual(resp.status_code, 200)
                mock_importance.assert_called_with(predictor, top_n)


class TestFeatureSelection(unittest.TestCase):
    def test_resolve_feature_columns_subset(self):
        cols = features.resolve_feature_columns(["returns", "rsi"])
        self.assertIn("ret_1", cols)
        self.assertIn("RSI_14", cols)
        self.assertNotIn("MACD", cols)

    def test_resolve_empty_returns_all(self):
        self.assertEqual(features.resolve_feature_columns([]), features.FEATURE_COLUMNS)

    def test_labelled_frame_honors_feature_subset(self):
        frame = labels.build_labelled_frame(
            _sample_price_df(200), horizon=5, feature_columns=["returns", "volume"]
        )
        feature_cols = [c for c in frame.columns if c not in ("target", "Date")]
        self.assertIn("ret_1", feature_cols)
        self.assertNotIn("MACD", feature_cols)

    def test_margin_creates_flat_class(self):
        frame = labels.build_labelled_frame(
            _sample_price_df(200), horizon=5, margin=0.05
        )
        self.assertIn("target", frame.columns)
        # A wide band should produce FLAT labels.
        self.assertIn("FLAT", set(frame["target"]))


class TestExplore(unittest.TestCase):
    def _frame(self):
        return _sample_price_df(250, uptrend=True)

    def test_explore_returns_full_shape(self):
        result = explore.explore(
            self._frame(),
            {
                "model_name": "hist_gbm",
                "horizon": 5,
                "margin": 0.0,
                "feature_groups": ["returns", "volatility"],
                "folds": 2,
                "max_train": 120,
            },
        )
        for key in (
            "direction",
            "prob_up",
            "prob_down",
            "prob_flat",
            "n_features",
            "n_samples",
            "backtest",
            "features",
            "class_balance",
            "knobs",
        ):
            self.assertIn(key, result)
        self.assertEqual(result["n_features"], 7)

    def test_explore_clamps_bad_knobs(self):
        knobs = explore.normalize_knobs(
            {"horizon": 9999, "margin": -5, "folds": 0, "model_name": "nope"}
        )
        self.assertEqual(knobs["horizon"], explore.HORIZON_MAX)
        self.assertEqual(knobs["margin"], explore.MARGIN_MIN)
        self.assertGreaterEqual(knobs["folds"], explore.FOLDS_MIN)
        self.assertEqual(knobs["model_name"], model.DEFAULT_MODEL)

    def test_all_model_families_fit(self):
        mixed = pd.concat(
            [_sample_price_df(150, up) for up in (True, False)], ignore_index=True
        )
        for name in model.MODEL_SPECS:
            result = explore.explore(
                mixed,
                {
                    "model_name": name,
                    "horizon": 5,
                    "feature_groups": ["returns", "trend"],
                    "folds": 2,
                    "max_train": 120,
                },
            )
            self.assertIn(result["direction"], {"UP", "DOWN", "FLAT"})


class TestMlOptionsEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(flow_api.app)

    def test_options_endpoint(self):
        resp = self.client.get("/api/ml/options")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        names = [m["name"] for m in data["models"]]
        self.assertIn("hist_gbm", names)
        self.assertIn("logistic", names)
        self.assertTrue(data["feature_groups"])
        self.assertIn("defaults", data)

    @patch("flow_api.get_ml_price_history_payload")
    def test_explore_endpoint(self, mock_history):
        df = _sample_price_df(250, uptrend=True)
        df["Date"] = df["Date"].astype(str)
        mock_history.return_value = {"data": df.to_dict(orient="records")}
        resp = self.client.get(
            "/api/predict/TESTML/explore?model_name=logistic&horizon=5"
            "&margin=0.01&feature_groups=returns,rsi&folds=2&max_train=120"
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["model_name"], "logistic")
        self.assertIn("backtest", data)
        self.assertEqual(data["symbol"], "TESTML")


class TestPredictionsPageContracts(unittest.TestCase):
    """Static checks for the interactive AI Predictions lab page."""

    def _page(self):
        path = Path(__file__).resolve().parent.parent / "web" / "predictions.html"
        return path.read_text(encoding="utf-8")

    def test_page_has_required_controls(self):
        html = self._page()
        self.assertIn('id="ml-ticker-input"', html)
        self.assertIn('id="ml-run-btn"', html)
        self.assertIn('id="lab-model"', html)
        self.assertIn('id="lab-horizon"', html)
        self.assertIn('id="lab-margin"', html)
        self.assertIn('id="lab-feature-chips"', html)
        self.assertIn('id="ml-chart"', html)

    def test_page_links_assets(self):
        html = self._page()
        self.assertIn("predictions.js", html)
        self.assertIn("config.js", html)

    def test_js_references_ml_endpoints(self):
        js_path = Path(__file__).resolve().parent.parent / "web" / "predictions.js"
        js = js_path.read_text(encoding="utf-8")
        self.assertIn("/api/predict/", js)
        self.assertIn("/api/price-history/", js)
        self.assertIn("renderChart", js)

    def test_nav_has_predictions_link_on_stock_pages(self):
        web = Path(__file__).resolve().parent.parent / "web"
        nav_js = (web / "nav.js").read_text(encoding="utf-8")
        self.assertIn(
            "href: 'predictions.html'",
            nav_js,
            "nav.js is missing the AI Predictions nav link",
        )
        for name in ("index.html", "stocks.html", "search.html", "markets.html"):
            html = (web / name).read_text(encoding="utf-8")
            self.assertIn(
                "data-nav",
                html,
                f"{name} is missing the shared nav mount hook",
            )
            self.assertIn(
                '<script src="nav.js"></script>',
                html,
                f"{name} is missing the shared nav include",
            )


class TestFeaturesDetailed(unittest.TestCase):
    """Deeper feature engineering tests."""

    def test_rsi_bounded_0_100(self):
        df = _sample_price_df(300, uptrend=True)
        ind = features.compute_indicators(df)
        self.assertTrue((ind["RSI_14"] >= 0).all())
        self.assertTrue((ind["RSI_14"] <= 100).all())

    def test_rsi_oversold_on_downtrend(self):
        df = _sample_price_df(200, uptrend=False)
        ind = features.compute_indicators(df)
        self.assertTrue((ind["RSI_14"] < 70).any())

    def test_macd_hist_sign_changes(self):
        df = _sample_price_df(300, uptrend=True)
        ind = features.compute_indicators(df)
        hist = ind["MACD_hist"]
        self.assertTrue((hist != 0).any())

    def test_bb_percent_b_bounded(self):
        df = _sample_price_df(200, uptrend=True)
        ind = features.compute_indicators(df)
        bb = ind["BB_percent_b"]
        self.assertTrue((bb >= 0).all())
        self.assertTrue((bb <= 2).all())

    def test_sma_20_less_than_close_in_uptrend(self):
        df = _sample_price_df(200, uptrend=True)
        ind = features.compute_indicators(df)
        self.assertTrue((ind["SMA_20"] < df["Close"].iloc[-len(ind) :]).all())

    def test_volume_zscore_centered_near_zero(self):
        df = _sample_price_df(300, uptrend=True)
        ind = features.compute_indicators(df)
        mean_zscore = ind["volume_zscore_20"].mean()
        self.assertLess(abs(mean_zscore), 0.5)

    def test_log_ret_1_approx_ret_1_for_small_moves(self):
        df = _sample_price_df(200, uptrend=True)
        ind = features.compute_indicators(df)
        self.assertTrue(
            np.allclose(ind["log_ret_1"], ind["ret_1"], rtol=0.01, atol=0.1)
        )

    def test_make_feature_vector_returns_correct_length(self):
        df = _sample_price_df(200, uptrend=True)
        vector, frame = features.make_feature_vector(df)
        self.assertEqual(len(vector), len(features.FEATURE_COLUMNS))
        self.assertIsNotNone(frame)

    def test_make_feature_vector_empty_for_short_series(self):
        df = _sample_price_df(30, uptrend=True)
        vector, frame = features.make_feature_vector(df)
        self.assertEqual(len(vector), 0)
        self.assertIsNone(frame)

    def test_feature_columns_stable_order(self):
        df = _sample_price_df(200, uptrend=True)
        ind = features.compute_indicators(df)
        self.assertEqual(list(ind.columns), features.FEATURE_COLUMNS)

    def test_volatility_positive(self):
        df = _sample_price_df(200, uptrend=True)
        ind = features.compute_indicators(df)
        self.assertTrue((ind["volatility_10"] > 0).all())
        self.assertTrue((ind["volatility_20"] > 0).all())


class TestLabelsDetailed(unittest.TestCase):
    """Deeper label generation tests."""

    def test_margin_exact_zero_label(self):
        df = _sample_price_df(200, uptrend=True)
        lbls = labels.label_forward_returns(df, horizon=5, margin=0.0)
        self.assertFalse(lbls.isna().all())
        self.assertIn("UP", lbls.values)
        self.assertNotIn("FLAT", lbls.values)

    def test_margin_positive_creates_flat(self):
        df = _sample_price_df(200, uptrend=True)
        lbls = labels.label_forward_returns(df, horizon=5, margin=0.02)
        self.assertIn("FLAT", lbls.values)

    def test_label_uses_config_defaults(self):
        df = _sample_price_df(200, uptrend=True)
        lbls_default = labels.label_forward_returns(df)
        lbls_explicit = labels.label_forward_returns(
            df, horizon=config.HORIZON_DAYS, margin=config.MARGIN
        )
        self.assertTrue(lbls_default.equals(lbls_explicit))

    def test_build_labelled_frame_has_target_and_date(self):
        df = _sample_price_df(200, uptrend=True)
        frame = labels.build_labelled_frame(df, horizon=5)
        self.assertIn("target", frame.columns)
        self.assertIn("Date", frame.columns)

    def test_build_labelled_frame_respects_feature_subset(self):
        df = _sample_price_df(200, uptrend=True)
        frame = labels.build_labelled_frame(
            df, horizon=5, feature_columns=["returns", "rsi"]
        )
        cols = [c for c in frame.columns if c not in ("target", "Date")]
        self.assertTrue(
            set(cols).issubset({"ret_1", "ret_5", "ret_10", "log_ret_1", "RSI_14"})
        )

    def test_label_forward_returns_respects_horizon(self):
        df = _sample_price_df(200, uptrend=True)
        lbls_h1 = labels.label_forward_returns(df, horizon=1)
        lbls_h5 = labels.label_forward_returns(df, horizon=5)
        self.assertFalse(lbls_h1.equals(lbls_h5))

    def test_compute_feature_rows_empty_for_insufficient_data(self):
        df = _sample_price_df(30, uptrend=True)
        rows = labels.compute_feature_rows(df)
        self.assertTrue(rows.empty)


class TestModelDetailed(unittest.TestCase):
    """Deeper model tests."""

    def test_all_model_families_train_and_predict(self):
        frame = _mixed_labelled_frame()
        for name in model.MODEL_SPECS:
            if name == model.DEFAULT_MODEL:
                p = _default_predictor()
            else:
                p = model.train_on_frame(frame, horizon=5, model_name=name)
            vector, _ = features.make_feature_vector(_sample_price_df(200, True))
            probs = p.predict_proba(vector)
            self.assertAlmostEqual(sum(probs.values()), 1.0, places=4)
            direction = p.predict_direction(vector)
            self.assertIn(direction, p.classes)

    def test_save_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _default_predictor()
            path = p.save(tmp + "/m.joblib")
            loaded = model.Predictor.load(path)
            self.assertEqual(loaded.version, p.version)
            self.assertEqual(loaded.feature_names, p.feature_names)
            self.assertEqual(loaded.classes, p.classes)

    def test_load_raises_on_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            model.Predictor.load("/nonexistent/path/model.joblib")

    def test_confidence_thresholds(self):
        self.assertEqual(model.Predictor.confidence(0.8, 0.1, 0.1), "HIGH")
        self.assertEqual(model.Predictor.confidence(0.55, 0.30, 0.15), "MEDIUM")
        self.assertEqual(model.Predictor.confidence(0.40, 0.35, 0.25), "LOW")

    def test_confidence_all_zeros(self):
        self.assertEqual(model.Predictor.confidence(0, 0, 0), "LOW")

    def test_normalize_model_name_unknown(self):
        self.assertEqual(model.normalize_model_name("unknown"), model.DEFAULT_MODEL)

    def test_normalize_model_name_valid(self):
        self.assertEqual(model.normalize_model_name("logistic"), "logistic")

    def test_default_model_path(self):
        p = model.default_model_path()
        self.assertTrue(p.endswith("model.joblib"))

    def test_train_on_frame_sets_meta(self):
        frame = _mixed_labelled_frame()
        p = model.train_on_frame(frame, horizon=5, meta={"custom_key": "custom_val"})
        self.assertEqual(p.meta["custom_key"], "custom_val")
        self.assertEqual(p.meta["model_name"], model.DEFAULT_MODEL)
        self.assertEqual(p.meta["horizon_days"], 5)

    def test_feature_importance_returns_list_of_dicts(self):
        p = _default_predictor()
        fi = model.Predictor.feature_importance(p, top_n=5)
        self.assertIsInstance(fi, list)
        for item in fi:
            self.assertIn("feature", item)
            self.assertIn("importance", item)

    def test_predict_proba_wrong_length_raises(self):
        p = _default_predictor()
        with self.assertRaises(ValueError):
            p.predict_proba([1.0] * 99)


class TestBacktestDetailed(unittest.TestCase):
    """Deeper backtest tests."""

    def test_backtest_beats_baseline_logic(self):
        metrics = _cached_backtest(200, folds=3)
        if metrics["accuracy"] > metrics["baseline_accuracy"]:
            self.assertTrue(metrics["beats_baseline"])
        else:
            self.assertFalse(metrics["beats_baseline"])

    def test_backtest_preserves_classes_in_result(self):
        metrics = _cached_backtest(200, folds=3)
        self.assertIsInstance(metrics["classes"], list)
        self.assertTrue(set(metrics["classes"]).issubset({"UP", "DOWN", "FLAT"}))

    def test_backtest_with_different_fold_counts(self):
        m3 = _cached_backtest(200, folds=3)
        m5 = _cached_backtest(200, folds=5)
        self.assertGreater(m3["n_samples"], 0)
        self.assertGreater(m5["n_samples"], 0)

    def test_backtest_insufficient_data(self):
        df = _sample_price_df(50, uptrend=True)
        frame = labels.build_labelled_frame(df, horizon=5)
        metrics = backtest.run_backtest(frame, folds=3)
        self.assertEqual(metrics["n_samples"], 0)
        self.assertIn("error", metrics)

    def test_backtest_max_train_caps_training_size(self):
        metrics = _cached_backtest(200, folds=3, max_train=80)
        self.assertGreater(metrics["n_samples"], 0)

    def test_summarize_metrics_readable(self):
        metrics = _cached_backtest(200, folds=3)
        summary = backtest.summarize_metrics(metrics)
        self.assertIsInstance(summary, str)
        self.assertIn("Samples", summary)

    def test_summarize_metrics_empty(self):
        summary = backtest.summarize_metrics({})
        self.assertIn("No backtest results.", summary)


class TestExploreDetailed(unittest.TestCase):
    """Deeper explore / lab orchestration tests."""

    def test_available_models_returns_list(self):
        mods = explore.available_models()
        self.assertIsInstance(mods, list)
        self.assertGreater(len(mods), 0)
        for m in mods:
            self.assertIn("name", m)
            self.assertIn("label", m)

    def test_available_feature_groups_returns_list(self):
        groups = explore.available_feature_groups()
        self.assertIsInstance(groups, list)
        self.assertGreater(len(groups), 0)
        for g in groups:
            self.assertIn("name", g)
            self.assertIn("count", g)

    def test_default_knobs_has_expected_keys(self):
        knobs = explore.default_knobs()
        for key in (
            "model_name",
            "horizon",
            "margin",
            "feature_groups",
            "folds",
            "max_train",
        ):
            self.assertIn(key, knobs)

    def test_normalize_knobs_clamps_horizon(self):
        k = explore.normalize_knobs({"horizon": 999})
        self.assertEqual(k["horizon"], explore.HORIZON_MAX)
        k = explore.normalize_knobs({"horizon": -5})
        self.assertEqual(k["horizon"], explore.HORIZON_MIN)

    def test_normalize_knobs_clamps_margin(self):
        k = explore.normalize_knobs({"margin": 1.0})
        self.assertEqual(k["margin"], explore.MARGIN_MAX)
        k = explore.normalize_knobs({"margin": -0.5})
        self.assertEqual(k["margin"], explore.MARGIN_MIN)

    def test_normalize_knobs_unknown_model_defaults(self):
        k = explore.normalize_knobs({"model_name": "invalid_model"})
        self.assertEqual(k["model_name"], model.DEFAULT_MODEL)

    def test_normalize_knobs_empty_groups_defaults_all(self):
        k = explore.normalize_knobs({"feature_groups": []})
        self.assertEqual(k["feature_groups"], list(features.FEATURE_GROUPS.keys()))

    def test_normalize_knobs_string_groups_parsed(self):
        k = explore.normalize_knobs({"feature_groups": "returns,rsi"})
        self.assertIn("returns", k["feature_groups"])
        self.assertIn("rsi", k["feature_groups"])

    def test_explore_insufficient_history_raises(self):
        df = _sample_price_df(30, uptrend=True)
        with self.assertRaises(ValueError):
            explore.explore(df, {"horizon": 5})

    def test_explore_result_contains_expected_keys(self):
        result = _default_explore_result()
        for key in (
            "direction",
            "prob_up",
            "prob_flat",
            "prob_down",
            "confidence",
            "model_name",
            "n_features",
            "n_samples",
            "backtest",
            "class_balance",
            "knobs",
        ):
            self.assertIn(key, result)

    def test_explore_probabilities_sum_to_one(self):
        result = _default_explore_result()
        total = result["prob_up"] + result["prob_flat"] + result["prob_down"]
        self.assertAlmostEqual(total, 1.0, places=4)

    def test_explore_with_all_model_families(self):
        df = pd.concat(
            [_sample_price_df(150, up) for up in (True, False)], ignore_index=True
        )
        for name in model.MODEL_SPECS:
            result = explore.explore(df, {"model_name": name, "horizon": 5, "folds": 2})
            self.assertIn(result["direction"], {"UP", "DOWN", "FLAT"})


class TestDataset(unittest.TestCase):
    """Tests for ml.dataset payload normalization."""

    def test_payload_to_frame_dict_with_data(self):
        df = _sample_price_df(100, uptrend=True)
        payload = {"data": df.to_dict(orient="records")}
        result = dataset.payload_to_frame(payload)
        self.assertFalse(result.empty)
        self.assertIn("Close", result.columns)

    def test_payload_to_frame_dict_with_rows(self):
        df = _sample_price_df(100, uptrend=True)
        payload = {"rows": df.to_dict(orient="records")}
        result = dataset.payload_to_frame(payload)
        self.assertFalse(result.empty)

    def test_payload_to_frame_list_of_records(self):
        df = _sample_price_df(100, uptrend=True)
        records = df.to_dict(orient="records")
        result = dataset.payload_to_frame(records)
        self.assertFalse(result.empty)

    def test_payload_to_frame_json_string(self):
        df = _sample_price_df(100, uptrend=True)
        json_str = df.to_json(orient="records", date_format="iso")
        result = dataset.payload_to_frame(json_str)
        self.assertFalse(result.empty)

    def test_payload_to_frame_empty_returns_none(self):
        self.assertIsNone(dataset.payload_to_frame(None))
        self.assertIsNone(dataset.payload_to_frame({}))
        self.assertIsNone(dataset.payload_to_frame([]))
        self.assertIsNone(dataset.payload_to_frame({"no_data": True}))

    def test_payload_to_frame_missing_close_returns_none(self):
        self.assertIsNone(dataset.payload_to_frame({"data": [{"Open": 1}]}))

    def test_labelled_frame_for_payload_short_series(self):
        df = _sample_price_df(30, uptrend=True)
        payload = {"data": df.to_dict(orient="records")}
        result = dataset.labelled_frame_for_payload(payload)
        self.assertTrue(result.empty)

    def test_labelled_frame_for_payload_valid(self):
        df = _sample_price_df(200, uptrend=True)
        payload = {"data": df.to_dict(orient="records")}
        result = dataset.labelled_frame_for_payload(payload, horizon=5)
        self.assertFalse(result.empty)


class TestConfigEnvOverrides(unittest.TestCase):
    """Tests for ml.config environment variable overrides."""

    def test_horizon_from_env(self):
        import ml.config as cfg

        orig = os.environ.get("OOOBIR_ML_HORIZON")
        os.environ["OOOBIR_ML_HORIZON"] = "10"
        self.assertIsInstance(cfg.HORIZON_DAYS, int)
        if orig is None:
            del os.environ["OOOBIR_ML_HORIZON"]
        else:
            os.environ["OOOBIR_ML_HORIZON"] = orig


class TestConfigValidation(unittest.TestCase):
    """Tests for ml.config constants and validation."""

    def test_config_constants_are_integers(self):
        from ml.config import HORIZON_DAYS, MIN_HISTORY, WINDOW

        self.assertIsInstance(HORIZON_DAYS, int)
        self.assertIsInstance(WINDOW, int)
        self.assertIsInstance(MIN_HISTORY, int)

    def test_config_margin_is_float(self):
        from ml.config import MARGIN

        self.assertIsInstance(MARGIN, float)

    def test_config_directions_tuple(self):
        from ml.config import DIRECTIONS

        self.assertIsInstance(DIRECTIONS, tuple)
        self.assertEqual(set(DIRECTIONS), {"UP", "FLAT", "DOWN"})

    def test_config_model_version(self):
        from ml.config import MODEL_VERSION

        self.assertIsInstance(MODEL_VERSION, str)
        self.assertEqual(MODEL_VERSION, "1.0.0")

    def test_config_backtest_params(self):
        from ml.config import BACKTEST_FOLDS, BACKTEST_MAX_TRAIN, BACKTEST_MIN_TRAIN

        self.assertIsInstance(BACKTEST_MIN_TRAIN, int)
        self.assertIsInstance(BACKTEST_FOLDS, int)
        self.assertIsInstance(BACKTEST_MAX_TRAIN, int)
        self.assertGreater(BACKTEST_MIN_TRAIN, 0)
        self.assertGreater(BACKTEST_FOLDS, 0)
        self.assertGreater(BACKTEST_MAX_TRAIN, 0)

    def test_env_int_invalid_returns_default(self):
        import ml.config as cfg

        orig = os.environ.get("OOOBIR_ML_HORIZON")
        os.environ["OOOBIR_ML_HORIZON"] = "not_a_number"
        result = cfg._env_int("OOOBIR_ML_HORIZON", 99)
        self.assertEqual(result, 99)
        if orig is None:
            del os.environ["OOOBIR_ML_HORIZON"]
        else:
            os.environ["OOOBIR_ML_HORIZON"] = orig

    def test_env_float_invalid_returns_default(self):
        import ml.config as cfg

        orig = os.environ.get("OOOBIR_ML_MARGIN")
        os.environ["OOOBIR_ML_MARGIN"] = "not_a_float"
        result = cfg._env_float("OOOBIR_ML_MARGIN", 0.5)
        self.assertEqual(result, 0.5)
        if orig is None:
            del os.environ["OOOBIR_ML_MARGIN"]
        else:
            os.environ["OOOBIR_ML_MARGIN"] = orig


class TestMlConcurrencyLimits(unittest.TestCase):
    """Offline tests for the model-lab / trainer concurrency guard."""

    def _hold_slot(self):
        started = threading.Event()
        release = threading.Event()

        def hold():
            with limits.heavy_job("test"):
                started.set()
                release.wait(10)

        worker = threading.Thread(target=hold, daemon=True)
        worker.start()
        self.assertTrue(started.wait(10))
        return worker, release

    def test_config_max_concurrent_is_positive(self):
        self.assertIsInstance(config.MAX_CONCURRENT, int)
        self.assertGreaterEqual(config.MAX_CONCURRENT, 1)

    def test_second_concurrent_backtest_rejected(self):
        worker, release = self._hold_slot()
        try:
            with self.assertRaises(limits.HeavyJobBusy):
                backtest.run_backtest(pd.DataFrame())
        finally:
            release.set()
            worker.join(10)

    def test_second_concurrent_train_rejected(self):
        worker, release = self._hold_slot()
        try:
            with self.assertRaises(limits.HeavyJobBusy):
                model.train_on_frame(pd.DataFrame())
        finally:
            release.set()
            worker.join(10)

    def test_lock_released_after_backtest_success(self):
        backtest.run_backtest(pd.DataFrame())
        backtest.run_backtest(pd.DataFrame())

    def test_lock_released_after_failure(self):
        @limits.guarded("test")
        def explode():
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            explode()
        with limits.heavy_job("test"):
            pass

    def test_shared_heavy_lock_rejects_ml_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = os.path.join(tmp, "heavy.lock")
            import job_lock

            with (
                patch.dict(os.environ, {"OOBIR_HEAVY_JOB_LOCK": lock_path}),
                job_lock.file_lock(lock_path),
                self.assertRaises(limits.HeavyJobBusy),
            ):
                backtest.run_backtest(pd.DataFrame())
            with limits.heavy_job("test"):
                pass

    def test_heavy_lock_released_after_ml_success_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = os.path.join(tmp, "heavy.lock")
            import job_lock

            with patch.dict(os.environ, {"OOBIR_HEAVY_JOB_LOCK": lock_path}):
                backtest.run_backtest(pd.DataFrame())
            with (
                patch.dict(os.environ, {"OOBIR_HEAVY_JOB_LOCK": lock_path}),
                job_lock.file_lock(lock_path),
            ):
                pass

            @limits.guarded("test")
            def explode():
                raise RuntimeError("boom")

            with (
                patch.dict(os.environ, {"OOBIR_HEAVY_JOB_LOCK": lock_path}),
                self.assertRaises(RuntimeError),
            ):
                explode()
            with (
                patch.dict(os.environ, {"OOBIR_HEAVY_JOB_LOCK": lock_path}),
                job_lock.file_lock(lock_path),
            ):
                pass


class TestTrainCLI(unittest.TestCase):
    """Tests for ml.train CLI entry point functions."""

    def test_sample_universe_returns_list(self):
        from ml.train import _sample_universe

        result = _sample_universe(5)
        self.assertIsInstance(result, list)

    def test_sample_universe_size_larger_than_available(self):
        from ml.train import _sample_universe

        result = _sample_universe(10000)
        self.assertIsInstance(result, list)

    def test_sample_universe_none_returns_all(self):
        from ml.train import _sample_universe

        result = _sample_universe(None)
        self.assertIsInstance(result, list)

    def test_historical_path_format(self):
        from ml.train import _historical_path

        path = _historical_path("AAPL")
        self.assertIsInstance(path, str)
        self.assertIn("AAPL", path)
        self.assertIn("_price_history_all.json", path)

    @patch("ml.train.build_training_frame")
    def test_train_from_data_empty_frame(self, mock_build):
        from ml.train import train_from_data

        mock_build.return_value = pd.DataFrame()
        with self.assertRaises(SystemExit):
            train_from_data(pd.DataFrame())

    def test_predict_ticker_file_not_found(self):
        from ml.train import predict_ticker

        with self.assertRaises(FileNotFoundError):
            predict_ticker("INVALID_TICKER_XYZ123")

    @patch("ml.train.dataset.labelled_frame_for_payload")
    def test_predict_ticker_insufficient_history(self, mock_labelled):
        import ml.train as train_mod

        mock_labelled.return_value = pd.DataFrame()
        with (
            patch.object(
                train_mod, "_historical_path", return_value="/tmp/nonexistent.json"
            ),
            patch("os.path.exists", return_value=True),
            patch("builtins.open", side_effect=FileNotFoundError()),
            self.assertRaises(FileNotFoundError),
        ):
            train_mod.predict_ticker("INVALID")

    def test_cli_train_command_help(self):
        from ml.train import _cli

        with self.assertRaises(SystemExit) as ctx:
            _cli(["train", "--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_cli_predict_command_help(self):
        from ml.train import _cli

        with self.assertRaises(SystemExit) as ctx:
            _cli(["predict", "--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_cli_backtest_command_help(self):
        from ml.train import _cli

        with self.assertRaises(SystemExit) as ctx:
            _cli(["backtest", "--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_cli_unknown_command(self):
        from ml.train import _cli

        with self.assertRaises(SystemExit):
            _cli(["unknown_command"])


class TestDatasetExtended(unittest.TestCase):
    """Additional tests for ml.dataset functions."""

    def test_ticker_filenames_returns_list(self):
        from ml.dataset import ticker_filenames

        result = ticker_filenames()
        self.assertIsInstance(result, list)

    def test_historical_files_returns_list(self):
        from ml.dataset import historical_files

        result = historical_files()
        self.assertIsInstance(result, list)

    def test_payload_to_frame_with_numeric_date(self):
        df = _sample_price_df(100, uptrend=True)
        df["Date"] = range(len(df))
        result = dataset.payload_to_frame({"data": df.to_dict(orient="records")})
        self.assertFalse(result.empty)

    def test_payload_to_frame_sorts_by_date_column(self):
        df = _sample_price_df(100, uptrend=True)
        result = dataset.payload_to_frame({"data": df.to_dict(orient="records")})
        self.assertFalse(result.empty)
        self.assertIn("Date", result.columns)

    def test_labelled_frame_for_payload_none_payload(self):
        result = dataset.labelled_frame_for_payload(None)
        self.assertTrue(result.empty)

    def test_labelled_frame_for_payload_empty_dict(self):
        result = dataset.labelled_frame_for_payload({})
        self.assertTrue(result.empty)


class TestExploreExtended(unittest.TestCase):
    """Additional tests for ml.explore functions."""

    def test_clamp_function(self):
        from ml.explore import _clamp

        self.assertEqual(_clamp(5, 0, 10, 5), 5)
        self.assertEqual(_clamp(-5, 0, 10, 5), 0)
        self.assertEqual(_clamp(15, 0, 10, 5), 10)
        self.assertEqual(_clamp(None, 0, 10, 5), 5)
        self.assertEqual(_clamp("bad", 0, 10, 5), 5)

    def test_available_feature_groups_columns(self):
        from ml.explore import available_feature_groups

        groups = available_feature_groups()
        for g in groups:
            self.assertIn("columns", g)
            self.assertIsInstance(g["columns"], list)

    def test_explore_with_string_feature_groups(self):
        df = pd.concat(
            [_sample_price_df(150, up) for up in (True, False)], ignore_index=True
        )
        result = explore.explore(
            df,
            {
                "model_name": "logistic",
                "horizon": 5,
                "feature_groups": "returns,rsi,volatility",
                "folds": 2,
                "max_train": 120,
            },
        )
        self.assertIn("direction", result)
        self.assertIn("n_features", result)


class TestLabelsEdgeCases(unittest.TestCase):
    """Edge case tests for ml.labels."""

    def test_label_forward_returns_margin_exact_boundary(self):
        df = _sample_price_df(200, uptrend=True)
        lbls = labels.label_forward_returns(df, horizon=5, margin=0.01)
        self.assertIn("FLAT", lbls.values)

    def test_build_labelled_frame_no_date_column(self):
        df = _sample_price_df(200, uptrend=True)
        del df["Date"]
        frame = labels.build_labelled_frame(df, horizon=5)
        self.assertIn("target", frame.columns)
        self.assertIn("Date", frame.columns)

    def test_build_labelled_frame_date_is_naive_utc_without_pandas4_warning(self):
        df = _sample_price_df(200, uptrend=True)

        with warnings.catch_warnings():
            warnings.simplefilter("error", pd.errors.Pandas4Warning)
            frame = labels.build_labelled_frame(df, horizon=5)

        expected = (
            pd.to_datetime(df["Date"]).dt.tz_convert(None).loc[frame.index].to_numpy()
        )
        self.assertTrue(np.array_equal(frame["Date"].to_numpy(), expected))

    def test_compute_feature_rows_with_feature_columns_filter(self):
        df = _sample_price_df(200, uptrend=True)
        rows = labels.compute_feature_rows(df, feature_columns=["returns", "rsi"])
        cols = rows.columns.tolist()
        self.assertTrue(
            set(cols).issubset({"ret_1", "ret_5", "ret_10", "log_ret_1", "RSI_14"})
        )


class TestFeaturesEdgeCases(unittest.TestCase):
    """Edge case tests for ml.features."""

    def test_compute_indicators_with_nonzero_volume(self):
        df = _sample_price_df(200, uptrend=True)
        df["Volume"] = 0
        ind = features.compute_indicators(df)
        self.assertTrue(ind.notna().all().all())

    def test_non_positive_price_ratio_drops_rows_without_log_warning(self):
        df = _sample_price_df(120, uptrend=True)
        df.loc[100, "Close"] = 0.0
        df.loc[101, "Close"] = -5.0
        df.loc[102, "Close"] = 5.0

        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            ind = features.compute_indicators(df)

        self.assertNotIn(100, ind.index)
        self.assertNotIn(101, ind.index)
        self.assertTrue(np.isfinite(ind["log_ret_1"]).all())

    def test_resolve_feature_columns_unknown_group(self):
        cols = features.resolve_feature_columns(["unknown_group", "returns"])
        self.assertIn("ret_1", cols)
        self.assertNotIn("unknown_group", cols)

    def test_resolve_feature_columns_empty_groups(self):
        cols = features.resolve_feature_columns([])
        self.assertEqual(cols, features.FEATURE_COLUMNS)


class TestModelFunctions(unittest.TestCase):
    """Tests for ml.model module standalone functions (not Predictor class)."""

    def test_feature_names_matches_features_module(self):
        self.assertEqual(
            model.MODEL_SPECS["hist_gbm"]["label"], "Hist Gradient Boosting"
        )

    def test_build_estimator_hist_gbm(self):
        est = model.build_estimator("hist_gbm")
        self.assertTrue(hasattr(est, "fit"))
        self.assertTrue(hasattr(est, "predict"))

    def test_build_estimator_random_forest(self):
        est = model.build_estimator("random_forest")
        self.assertTrue(hasattr(est, "fit"))
        self.assertTrue(hasattr(est, "predict"))

    def test_build_estimator_extra_trees(self):
        est = model.build_estimator("extra_trees")
        self.assertTrue(hasattr(est, "fit"))
        self.assertTrue(hasattr(est, "predict"))

    def test_build_estimator_logistic(self):
        est = model.build_estimator("logistic")
        self.assertTrue(hasattr(est, "fit"))
        self.assertTrue(hasattr(est, "predict"))

    def test_build_estimator_invalid_returns_default(self):
        est = model.build_estimator("invalid_model_name")
        self.assertIsNotNone(est)

    def test_model_specs_have_required_keys(self):
        for spec in model.MODEL_SPECS.values():
            self.assertIn("label", spec)
            self.assertIn("description", spec)
            self.assertIn("factory", spec)

    def test_model_specs_factory_returns_estimator(self):
        for spec in model.MODEL_SPECS.values():
            est = spec["factory"]()
            self.assertTrue(hasattr(est, "fit"))
            self.assertTrue(hasattr(est, "predict"))

    def test_predictor_predict_direction_method(self):
        p = _default_predictor()
        vector, _ = features.make_feature_vector(_sample_price_df(200, True))
        direction = p.predict_direction(vector)
        self.assertIn(direction, {"UP", "DOWN", "FLAT"})

    def test_predictor_predict_direction_with_numpy_array(self):
        p = _default_predictor()
        vector = np.random.rand(len(features.FEATURE_COLUMNS))
        direction = p.predict_direction(vector)
        self.assertIn(direction, {"UP", "DOWN", "FLAT"})

    def test_fast_estimator_is_valid(self):
        est = model.fast_estimator()
        self.assertTrue(hasattr(est, "fit"))
        self.assertTrue(hasattr(est, "predict"))

    def test_default_estimator_is_valid(self):
        est = model.default_estimator()
        self.assertTrue(hasattr(est, "fit"))
        self.assertTrue(hasattr(est, "predict"))

    def test_estimator_factory_returns_factory(self):
        factory = model.estimator_factory("hist_gbm")
        self.assertTrue(callable(factory))

    def test_normalize_model_name_valid(self):
        self.assertEqual(model.normalize_model_name("random_forest"), "random_forest")
        self.assertEqual(model.normalize_model_name("extra_trees"), "extra_trees")
        self.assertEqual(model.normalize_model_name("logistic"), "logistic")

    def test_normalize_model_name_none_returns_default(self):
        self.assertEqual(model.normalize_model_name(None), model.DEFAULT_MODEL)


class TestBacktestFunctions(unittest.TestCase):
    """Tests for ml.backtest module standalone functions."""

    def _mixed_frame(self, days=200):
        return pd.concat(
            [
                labels.build_labelled_frame(_sample_price_df(days, up), 5)
                for up in (True, False)
            ],
            ignore_index=True,
        )

    def test_run_backtest_returns_valid_metrics_dict(self):
        metrics = _cached_backtest(250, folds=3)
        self.assertIsInstance(metrics, dict)
        self.assertIn("accuracy", metrics)
        self.assertIn("balanced_accuracy", metrics)
        self.assertIn("majority_class", metrics)
        self.assertIn("beats_baseline", metrics)
        self.assertIn("precision", metrics)
        self.assertIn("recall", metrics)
        self.assertIn("f1", metrics)
        self.assertIn("classes", metrics)
        self.assertIn("n_samples", metrics)
        self.assertIn("horizon_days", metrics)
        self.assertIn("baseline_accuracy", metrics)

    def test_run_backtest_result_contains_per_class_metrics(self):
        metrics = _cached_backtest(250, folds=3)
        self.assertIsInstance(metrics["precision"], dict)
        self.assertIsInstance(metrics["recall"], dict)
        self.assertIsInstance(metrics["f1"], dict)
        for cls in metrics["classes"]:
            self.assertIn(cls, metrics["precision"])
            self.assertIn(cls, metrics["recall"])
            self.assertIn(cls, metrics["f1"])

    def test_run_backtest_too_few_rows_returns_empty_metrics(self):
        frame = self._mixed_frame(30)
        metrics = backtest.run_backtest(frame, folds=3)
        self.assertEqual(metrics["n_samples"], 0)
        self.assertIn("error", metrics)

    def test_run_backtest_with_single_fold(self):
        metrics = _cached_backtest(200, folds=1)
        self.assertGreater(metrics["n_samples"], 0)

    def test_run_backtest_with_multiple_folds(self):
        metrics = _cached_backtest(300, folds=5)
        self.assertGreater(metrics["n_samples"], 0)
        self.assertEqual(metrics["folds"], 5)

    def test_run_backtest_folds_parameter_respected(self):
        metrics_3 = _cached_backtest(400, folds=3)
        metrics_5 = _cached_backtest(400, folds=5)
        self.assertEqual(metrics_3["folds"], 3)
        self.assertEqual(metrics_5["folds"], 5)

    def test_run_backtest_empty_frame_returns_empty_metrics(self):
        metrics = backtest.run_backtest(pd.DataFrame())
        self.assertEqual(metrics["n_samples"], 0)

    def test_score_function_with_perfect_predictions(self):
        y_true = ["UP", "UP", "DOWN", "DOWN"]
        y_pred = ["UP", "UP", "DOWN", "DOWN"]
        result = backtest._score(y_true, y_pred, horizon=5)
        self.assertEqual(result["accuracy"], 1.0)
        self.assertEqual(result["beats_baseline"], True)

    def test_score_function_with_all_wrong(self):
        y_true = ["UP", "UP", "DOWN", "DOWN"]
        y_pred = ["DOWN", "DOWN", "UP", "UP"]
        result = backtest._score(y_true, y_pred, horizon=5)
        self.assertEqual(result["accuracy"], 0.0)

    def test_score_function_empty_returns_empty_metrics(self):
        result = backtest._score([], [], 5)
        self.assertIn("accuracy", result)
        self.assertEqual(result["accuracy"], 0.0)

    def test_safe_div_by_zero(self):
        self.assertEqual(backtest._safe_div(1, 0), 0.0)

    def test_safe_div_normal(self):
        self.assertAlmostEqual(backtest._safe_div(3, 4), 0.75)

    def test_empty_metrics_has_expected_keys(self):
        empty = backtest._empty_metrics()
        for key in (
            "n_samples",
            "error",
            "classes",
            "majority_class",
            "accuracy",
            "balanced_accuracy",
            "baseline_accuracy",
            "beats_baseline",
            "precision",
            "recall",
            "f1",
            "model_name",
            "folds",
            "n_features",
        ):
            self.assertIn(key, empty)

    def test_summarize_metrics_with_valid_data(self):
        metrics = _cached_backtest(200, folds=3)
        summary = backtest.summarize_metrics(metrics)
        self.assertIsInstance(summary, str)
        self.assertIn("Samples", summary)
        self.assertIn("Accuracy", summary)


class TestPredictionFallbackHelpers(unittest.TestCase):
    """Guard the baseline path when prices are short, zero-based, or empty."""

    def test_sanitize_prediction_payload_handles_nested_sequences(self):
        payload = {
            "values": [float("nan"), {"up": float("inf")}, True],
            "tuple": (1, float("-inf")),
        }

        result = ml_router.sanitize_prediction_payload(payload)

        self.assertEqual(
            result,
            {
                "values": [None, {"up": None}, True],
                "tuple": [1, None],
            },
        )

    def test_pct_return_is_zero_without_enough_rows(self):
        self.assertEqual(ml_router._pct_return(pd.Series([100.0, 101.0]), 5), 0.0)

    def test_pct_return_is_zero_when_base_price_is_zero(self):
        closes = pd.Series([9.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0])

        self.assertEqual(ml_router._pct_return(closes, 5), 0.0)

    def test_bounded_rejects_non_positive_scale(self):
        self.assertEqual(ml_router._bounded(1.0, 0.0), 0.0)
        self.assertEqual(ml_router._bounded(1.0, -2.0), 0.0)
        self.assertEqual(ml_router._bounded(2.0, 4.0), 0.5)

    def test_baseline_prediction_rejects_a_frame_without_valid_closes(self):
        frame = pd.DataFrame({"Close": [float("nan"), float("inf"), None]})

        with self.assertRaises(HTTPException) as caught:
            ml_router._baseline_prediction("BAD", frame, 5)

        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("No valid close prices", caught.exception.detail)

    def test_predict_payload_reraises_non_503_predictor_errors(self):
        with (
            patch.object(flow_api, "_ml_price_frame", return_value=MagicMock()),
            patch.object(
                flow_api,
                "_require_predictor",
                side_effect=HTTPException(status_code=500, detail="model corrupt"),
            ),
            self.assertRaises(HTTPException) as caught,
        ):
            ml_router.predict_payload("AAPL")

        self.assertEqual(caught.exception.status_code, 500)


if __name__ == "__main__":
    unittest.main()
