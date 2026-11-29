"""Unit and integration tests for Phase 7 fundamentals ingestion and ratio engine."""

from decimal import Decimal

import pytest

from stock_intel.db import get_connection
from stock_intel.fundamentals import (
    compute_ratios_from_statements,
    ingest_sample_fundamentals,
)
from stock_intel.sample_backfill import SAMPLE_EQUITIES


def test_compute_ratios_handles_bank_missing_ebitda() -> None:
    """Banks often lack EBITDA and current_assets; ratio engine must handle None cleanly."""
    latest = {
        "revenue": Decimal("1000"),
        "net_income": Decimal("200"),
        "operating_income": None,
        "ebitda": None,
        "interest_expense": None,
        "total_equity": Decimal("1000"),
        "total_debt": None,
        "cash_and_equivalents": None,
        "current_assets": None,
        "current_liabilities": None,
        "free_cash_flow": None,
        "diluted_eps": Decimal("20"),
        "shares_outstanding": Decimal("10"),
    }
    prior = {"revenue": Decimal("800"), "net_income": Decimal("160")}
    ratios = compute_ratios_from_statements(latest, prior, latest_price=Decimal("400"))

    assert ratios["roe"] == Decimal("0.2")
    assert ratios["net_margin"] == Decimal("0.2")
    assert ratios["pe_ratio"] == Decimal("20")
    assert ratios["ev_ebitda"] is None
    assert ratios["current_ratio"] is None
    assert Decimal("0") <= ratios["fundamental_score"] <= Decimal("100")


@pytest.mark.live
def test_ingest_sample_fundamentals() -> None:
    """Verify financial statements and point-in-time ratios are stored for all 5 sample stocks."""
    summary = ingest_sample_fundamentals(SAMPLE_EQUITIES, delay_seconds=0.3)
    assert summary["statements_saved"] >= 20
    assert summary["ratios_saved"] == len(SAMPLE_EQUITIES)

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.symbol, s.sector, fr.roe, fr.pe_ratio, fr.fundamental_score
            FROM fundamental_ratios fr
            JOIN securities s ON s.id = fr.security_id
            WHERE s.symbol = ANY(%s)
            ORDER BY s.symbol;
            """,
            (list(SAMPLE_EQUITIES),),
        ).fetchall()
    assert len(rows) == len(SAMPLE_EQUITIES)
    for symbol, sector, roe, pe, score in rows:
        assert sector is not None
        assert score is not None and 0 <= float(score) <= 100
