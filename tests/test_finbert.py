"""Unit and integration tests for FinBERT sentiment analysis on Indian news."""

from stock_intel.finbert_sentiment import (
    score_texts_with_finbert,
    upgrade_events_with_finbert,
)


def test_score_texts_with_finbert() -> None:
    texts = [
        "TCS reports strong Q4 profit growth and wins multi-year deal.",
        "Company faces SEBI penalty and fraud investigation, shares plunge.",
        "RBI schedules monetary policy committee meeting for next week.",
    ]
    results = score_texts_with_finbert(texts)
    assert len(results) == 3
    assert results[0][0] == "positive"
    assert results[1][0] == "negative"
    for label, score in results:
        assert label in {"positive", "negative", "neutral"}
        assert 0.0 <= score <= 1.0


def test_upgrade_events_with_finbert() -> None:
    summary = upgrade_events_with_finbert(limit=20)
    assert summary["scored"] >= 0
    assert 0.0 <= summary["agreement_rate"] <= 1.0
