"""Unit tests for Telegram notification formatting and dry-run behavior."""

from stock_intel.notifications import format_recommendation_alert, send_telegram_alert


def test_format_and_dry_run_telegram_alert() -> None:
    sample_rec = {
        "symbol": "TCS",
        "sector": "Technology",
        "category": "Strong candidate",
        "reference_price": 2572.5,
        "reference_date": "2026-11-27",
        "horizon_days": 63,
        "composite_score": 77.89,
        "expected_return": 0.0804,
        "expected_return_range": (0.01, 0.15),
        "confidence_level": "MEDIUM",
        "model_version": "rules_v1.0",
    }
    msg = format_recommendation_alert(sample_rec)
    assert "[Strong candidate] TCS" in msg
    assert "INR 2572.5" in msg

    res = send_telegram_alert(msg, bot_token="", chat_id="")
    assert res["sent"] is False
    assert res["mode"] == "dry_run"
