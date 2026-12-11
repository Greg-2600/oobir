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
