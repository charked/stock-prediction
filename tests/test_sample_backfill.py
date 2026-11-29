"""Integration tests for 3-year sample backfill and corporate actions."""

import pytest

from stock_intel.db import get_connection
from stock_intel.sample_backfill import (
    BENCHMARK_SYMBOL,
    SAMPLE_EQUITIES,
    run_sample_backfill,
)


@pytest.mark.live
def test_run_sample_backfill() -> None:
    """Verify 3y OHLCV history and corporate actions are populated for sample stocks + Nifty 50."""
    results = run_sample_backfill(period="3y", delay_seconds=0.3)

    for symbol in (*SAMPLE_EQUITIES, BENCHMARK_SYMBOL):
        assert results[symbol]["price_rows"] > 500

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.symbol, COUNT(dp.id)
            FROM daily_prices dp
            JOIN securities s ON s.id = dp.security_id
            WHERE s.symbol = ANY(%s)
            GROUP BY s.symbol;
            """,
            (list(SAMPLE_EQUITIES) + [BENCHMARK_SYMBOL],),
        ).fetchall()
        counts = {symbol: count for symbol, count in rows}
        for symbol in (*SAMPLE_EQUITIES, BENCHMARK_SYMBOL):
            assert counts[symbol] > 500

        action_count = conn.execute("SELECT COUNT(*) FROM corporate_actions;").fetchone()
        assert action_count is not None and action_count[0] > 0
