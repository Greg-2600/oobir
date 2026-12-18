"""Offline contract tests for the ML predictions guide and README section."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "ML_PREDICTIONS.md").read_text(encoding="utf-8")


def _section(text, start, end):
    """Return the text between two headings."""
    return text[text.index(start) : text.index(end)]


def test_guide_documents_the_trend_baseline_fallback():
    api_reference = _section(GUIDE, "## 7. API reference", "## 8. CLI")
    assert "trend baseline" in api_reference
    assert "baseline: true" in api_reference
    assert "baseline-trend" in api_reference
    assert "requires a saved artifact" in api_reference


def test_status_table_does_not_claim_predict_needs_a_saved_model():
    status_codes = _section(GUIDE, "### Status codes", "## 8. CLI")
    row_503 = next(
        line for line in status_codes.splitlines() if line.startswith("| `503`")
    )
    assert "/features" in row_503
    assert "/predict`" not in row_503
    assert "saved artifact" not in row_503


def test_readme_points_model_training_at_the_features_route():
    assert "If `/api/predict/{symbol}` reports a 503" not in README
    assert (
        "`/api/predict/{symbol}` returns a transparent trend-baseline forecast"
        in README
    )
    assert "`/api/predict/{symbol}/features` instead returns 503" in README
    assert "trend baseline with `baseline` set to `true`" in README


def test_guide_lists_422_validation_bounds_alongside_insufficient_history():
    status_codes = _section(GUIDE, "### Status codes", "## 8. CLI")
    row_422 = next(
        line for line in status_codes.splitlines() if line.startswith("| `422`")
    )
    assert "Insufficient history" in row_422
    assert "`horizon` (must be 1..60)" in row_422
    assert "`top_n` (must be 1..50)" in row_422
    assert "`/api/price-history/{symbol}` date window" in row_422
    assert "`YYYY-MM-DD`" in row_422
    assert "`start` on or before `end`" in row_422


def test_readme_documents_endpoint_validation_bounds():
    endpoints = _section(README, "### API Endpoints", "### Example API Calls")
    lines = endpoints.splitlines()

    price_history = next(
        line for line in lines if line.startswith("- `GET /api/price-history/{symbol}`")
    )
    assert "`YYYY-MM-DD`" in price_history
    assert "valid calendar dates" in price_history
    assert "`start` on or before `end`" in price_history
    assert "HTTP 422" in price_history
    assert "before any market-data call" in price_history

    batch_predict = next(
        line for line in lines if line.startswith("- `GET /api/batch/predict?")
    )
    assert "`1..60`" in batch_predict
    assert "HTTP 422" in batch_predict

    predict = next(
        line for line in lines if line.startswith("- `GET /api/predict/{symbol}?")
    )
    assert "`1..60`" in predict
    assert "HTTP 422" in predict

    backtest = next(
        line
        for line in lines
        if line.startswith("- `GET /api/predict/{symbol}/backtest?")
    )
    assert "`1..60`" in backtest
    assert "HTTP 422" in backtest

    features = next(
        line
        for line in lines
        if line.startswith("- `GET /api/predict/{symbol}/features?")
    )
    assert "`1..50`" in features
    assert "defaults to `5`" in features
    assert "HTTP 422" in features
    assert "before the model loads" in features
