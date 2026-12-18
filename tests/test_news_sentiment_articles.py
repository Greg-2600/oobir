"""Focused offline tests for news-article filtering in the AI sentiment helper.

News payloads come from a third-party provider and can contain malformed
entries. ``flow.get_ai_news_sentiment`` must skip them without failing or
dropping the well-formed summaries that follow.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

import flow


@pytest.mark.parametrize(
    "news",
    [
        pytest.param([None, "headline", 42], id="non-dict-articles"),
        pytest.param([{"content": "plain text"}], id="non-dict-content"),
        pytest.param(
            [{"content": []}, {"content": None}],
            id="other-non-dict-content",
        ),
        pytest.param(
            [{"content": {}}, {"content": {"summary": ""}}],
            id="missing-or-blank-summaries",
        ),
    ],
)
def test_malformed_articles_yield_no_summaries(news):
    """Malformed entries are ignored instead of raising or reaching the LLM."""
    with (
        patch("db.get_cached_data", return_value=news),
        patch("flow._ensure_chat_backend"),
        patch("flow._chat_completion") as chat,
    ):
        result = flow.get_ai_news_sentiment("AAPL")

    assert result == (
        "No news summaries available for analysis. Check back later for market news."
    )
    chat.assert_not_called()


@pytest.mark.parametrize(
    ("news", "expected_prompt_text", "absence_checks"),
    [
        pytest.param(
            [
                {"content": {"summary": "Valid one"}},
                None,
                {"content": "not a dict"},
                {"content": {"summary": ""}},
                {"content": {"summary": "Valid two"}},
            ],
            "Valid one\nValid two",
            ("not a dict",),
            id="malformed-entries-between-valid-summaries",
        ),
        pytest.param(
            [
                {"content": {"summary": "Only valid"}},
                {"summary": "top-level summary is ignored"},
            ],
            "Only valid",
            ("top-level summary",),
            id="top-level-summary-is-not-a-content-summary",
        ),
    ],
)
def test_only_well_formed_summaries_reach_the_prompt(
    news, expected_prompt_text, absence_checks
):
    """Valid summaries survive while malformed neighbours are excluded."""
    response = SimpleNamespace(message=SimpleNamespace(content="neutral"))
    with (
        patch("db.get_cached_data", return_value=news),
        patch("flow._ensure_chat_backend"),
        patch("flow._chat_completion", return_value=response) as chat,
    ):
        result = flow.get_ai_news_sentiment("AAPL")

    assert result == "neutral"
    prompt = chat.call_args.kwargs["messages"][0]["content"]
    assert expected_prompt_text in prompt
    for unexpected in absence_checks:
        assert unexpected not in prompt
