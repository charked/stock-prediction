"""Integration tests for Phase 11 immutable prediction ledger and outcome evaluation."""

from datetime import date

from stock_intel.db import get_connection
from stock_intel.ledger import (
    evaluate_matured_predictions,
    record_recommendation,
    record_user_decision,
)
from stock_intel.recommendations import generate_recommendation


def test_ledger_record_decision_and_evaluate() -> None:
    # Backdate a historical recommendation to 2026-06-01 so 63 trading days have matured.
    hist_date = date(2026, 6, 1)
    rec = generate_recommendation("TCS", horizon_days=63, as_of_date=hist_date)
    rec_id = record_recommendation(rec)
    assert rec_id > 0

    dec_id = record_user_decision(rec_id, "WATCHLIST", notes="Phase 11 test decision")
    assert dec_id > 0

    summary = evaluate_matured_predictions()
    assert summary["evaluated"] >= 1

    with get_connection() as conn:
        outcome = conn.execute(
            """
            SELECT maturity_date, exit_price, actual_return, benchmark_return, excess_return, directional_hit
            FROM prediction_outcomes
            WHERE recommendation_id = %s;
            """,
            (rec_id,),
        ).fetchone()
    assert outcome is not None
    assert outcome[0] > hist_date
    assert outcome[1] > 0
    assert outcome[3] is not None
