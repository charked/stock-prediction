"""Unit and integration tests for Phase 10 recommendation engine."""

from stock_intel.recommendations import classify_recommendation, generate_recommendation
from stock_intel.sample_backfill import SAMPLE_EQUITIES


def test_classify_recommendation_rules() -> None:
    cat_strong, score_strong, pros, _ = classify_recommendation(
        fundamental_score=85.0,
        sma_200_ratio=0.12,
        rsi_14=55.0,
        vol_63d=0.22,
        net_news_sentiment=0.5,
        ml_expected_return=0.10,
        ml_low_confidence=False,
    )
    assert cat_strong == "Strong candidate"
    assert score_strong >= 75.0
    assert len(pros) >= 2

    cat_avoid, _, _, cons = classify_recommendation(
        fundamental_score=30.0,
        sma_200_ratio=-0.15,
        rsi_14=28.0,
        vol_63d=0.50,
        net_news_sentiment=-0.5,
        ml_expected_return=-0.10,
        ml_low_confidence=True,
    )
    assert cat_avoid == "Sell review"
    assert len(cons) >= 2


def test_generate_recommendation_for_sample_stocks() -> None:
    valid_categories = {
        "Strong candidate",
        "Buy candidate",
        "Watchlist",
        "Hold / Monitor",
        "Avoid",
        "Sell review",
    }
    for symbol in SAMPLE_EQUITIES:
        rec = generate_recommendation(symbol, horizon_days=63)
        assert rec["symbol"] == symbol
        assert rec["category"] in valid_categories
        assert rec["reference_price"] is not None
        assert rec["ml_forecast_available"] is False
        assert rec["expected_return"] is None
        assert len(rec["invalidation_conditions"]) > 10
