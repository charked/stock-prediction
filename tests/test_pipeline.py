"""Integration test for Phase 14 daily operational pipeline."""

from datetime import date

import pytest

from stock_intel.pipeline import run_daily_pipeline


@pytest.mark.live
def test_run_daily_pipeline() -> None:
    summary = run_daily_pipeline(
        as_of_date=date(2026, 11, 27),
        lookback_days=1,
        finbert_limit=5,
    )
    assert summary["as_of_date"] == "2026-11-27"
    assert "bhavcopy" in summary
    assert "news" in summary
    assert "ledger" in summary
