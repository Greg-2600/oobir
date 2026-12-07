"""Machine-learning prediction and model-lab endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator

import api_errors
import db
import flow
import flow_api
import ml

logger = logging.getLogger(__name__)

router = APIRouter()


class ExploreParams(BaseModel):
    model_name: str = "hist_gbm"
    horizon: int = 5
    margin: float = 0.0
    feature_groups: str = ""
    folds: int = 3
    max_train: int = 200

    @field_validator("model_name")
    @classmethod
    def validate_model_name(cls, v):
        valid = ("hist_gbm", "random_forest", "extra_trees", "logistic")
        if v not in valid:
            raise HTTPException(
                status_code=422, detail=f"model_name must be one of {valid}"
            )
        return v

    @field_validator("horizon")
    @classmethod
    def validate_horizon(cls, v):
        if not 1 <= v <= 60:
            raise HTTPException(
                status_code=422, detail="horizon must be between 1 and 60"
            )
        return v

    @field_validator("margin")
    @classmethod
    def validate_margin(cls, v):
        if not 0.0 <= v <= 0.10:
            raise HTTPException(
                status_code=422, detail="margin must be between 0.0 and 0.10"
            )
        return v

    @field_validator("folds")
    @classmethod
    def validate_folds(cls, v):
        if not 2 <= v <= 10:
            raise HTTPException(
                status_code=422, detail="folds must be between 2 and 10"
            )
        return v

    @field_validator("max_train")
    @classmethod
    def validate_max_train(cls, v):
        if not 60 <= v <= 2000:
            raise HTTPException(
                status_code=422, detail="max_train must be between 60 and 2000"
            )
        return v


@router.get("/api/ml/options")
def ml_options():
    """Return selectable model families, feature groups, and default knobs."""
    return JSONResponse(
        content={
            "models": ml.explore.available_models(),
            "feature_groups": ml.explore.available_feature_groups(),
            "defaults": ml.explore.default_knobs(),
            "bounds": {
                "horizon": [ml.explore.HORIZON_MIN, ml.explore.HORIZON_MAX],
                "margin": [ml.explore.MARGIN_MIN, ml.explore.MARGIN_MAX],
                "folds": [ml.explore.FOLDS_MIN, ml.explore.FOLDS_MAX],
                "max_train": [ml.explore.MAX_TRAIN_MIN, ml.explore.MAX_TRAIN_MAX],
            },
        }
    )


@router.get("/api/predict/{symbol}")
def predict_symbol(symbol: str, horizon: int | None = None):
    """Return a trained ML directional prediction for a symbol."""
    symbol = symbol.upper()
    logger.info("ML predict requested for %s", symbol)
    try:
        frame = flow_api._ml_price_frame(symbol)
        predictor = flow_api._require_predictor()
        vector, _ = ml.features.make_feature_vector(frame)
        probs = predictor.predict_proba(vector)
        direction = predictor.predict_direction(vector)
        low = {k.lower(): v for k, v in probs.items()}
        resolved_horizon = horizon if horizon is not None else ml.config.HORIZON_DAYS
        return JSONResponse(
            content={
                "symbol": symbol,
                "direction": direction,
                "probability": round(max(probs.values()), 4),
                "prob_up": round(low.get("up", 0.0), 4),
                "prob_flat": round(low.get("flat", 0.0), 4),
                "prob_down": round(low.get("down", 0.0), 4),
                "horizon_days": resolved_horizon,
                "confidence": predictor.confidence(
                    low.get("up", 0.0), low.get("down", 0.0), low.get("flat", 0.0)
                ),
                "model_version": predictor.version,
                "trained_on": predictor.trained_on,
            }
        )
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML predict error for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/predict/{symbol}/backtest")
def predict_backtest(symbol: str, horizon: int | None = None):
    """Run a walk-forward backtest for a single symbol and report metrics.

    Backtests refit several models and are comparatively expensive, so results
    are cached per (symbol, horizon) under the ``ml-backtest`` endpoint key.
    """
    symbol = symbol.upper()
    resolved = horizon if horizon is not None else ml.config.HORIZON_DAYS
    cache_key = f"{symbol}:{resolved}"
    cached = db.get_cached_data("ml-backtest", cache_key)
    if cached is not None:
        return JSONResponse(content=cached)

    logger.info("ML backtest requested for %s (horizon=%s)", symbol, resolved)
    try:
        frame = flow_api._ml_price_frame(symbol)
        df = ml.labels.build_labelled_frame(frame, horizon)
        metrics = ml.backtest.run_backtest(df, horizon=horizon)
        metrics["symbol"] = symbol
        try:
            db.set_cached_data("ml-backtest", metrics, cache_key)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("Failed to cache ML backtest for %s: %s", symbol, exc)
        return JSONResponse(content=metrics)
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except ml.limits.HeavyJobBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML backtest error for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/predict/{symbol}/explore")
def predict_explore(symbol: str, params: Annotated[ExploreParams, Depends()]):
    """Run an interactive model-lab experiment for a symbol from UI knobs.

    Trains a fresh model for the requested configuration and returns the live
    prediction, per-model feature drivers, class balance, and a walk-forward
    backtest -- all pure scikit-learn.
    """
    model_name = params.model_name
    horizon = params.horizon
    margin = params.margin
    feature_groups = params.feature_groups
    folds = params.folds
    max_train = params.max_train
    symbol = symbol.upper()
    logger.info(
        "ML explore for %s (model=%s horizon=%s margin=%s groups=%s)",
        symbol,
        model_name,
        horizon,
        margin,
        feature_groups or "all",
    )
    cache_key = "|".join(
        [
            symbol,
            str(model_name),
            str(horizon),
            str(margin),
            str(feature_groups),
            str(folds),
            str(max_train),
        ]
    )
    cached = flow_api._explore_cache_get(cache_key)
    if cached is not None:
        return JSONResponse(content=cached)
    try:
        payload = flow_api.get_ml_price_history_payload(symbol)
        frame = ml.dataset.payload_to_frame(payload)
        if frame is None or len(frame) < ml.config.MIN_HISTORY:
            raise HTTPException(
                status_code=422,
                detail=f"Insufficient history for {symbol}; need at least "
                f"{ml.config.MIN_HISTORY} rows",
            )
        knobs = {
            "model_name": model_name,
            "horizon": horizon,
            "margin": margin,
            "feature_groups": [g for g in feature_groups.split(",") if g],
            "folds": folds,
            "max_train": max_train,
        }
        result = ml.explore.explore(frame, knobs)
        result["symbol"] = symbol
        result["cached"] = False
        flow_api._explore_cache_put(cache_key, result)
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ml.limits.HeavyJobBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML explore error for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)


@router.get("/api/predict/{symbol}/features")
def predict_features(symbol: str, top_n: int = 5):
    """Return the top model feature contributions for a symbol."""
    symbol = symbol.upper()
    logger.info("ML features requested for %s", symbol)
    try:
        flow_api._ml_price_frame(symbol)
        predictor = flow_api._require_predictor()
        return JSONResponse(
            content={
                "symbol": symbol,
                "features": ml.model.Predictor.feature_importance(predictor, top_n),
                "model_version": predictor.version,
            }
        )
    except HTTPException:
        raise
    except flow.MarketDataError:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("ML features error for %s: %s", symbol, str(exc))
        api_errors.raise_for_unexpected(exc)
