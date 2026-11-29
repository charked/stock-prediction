"""Integration tests for Phase 4 market data schema."""

from stock_intel.db import get_connection, init_all_schemas


def test_market_data_tables_exist() -> None:
    """Verify daily_prices, corporate_actions, and ingestion_logs tables exist."""
    applied = init_all_schemas()
    assert "003_market_data_schema.sql" in applied

    expected_tables = {"daily_prices", "corporate_actions", "ingestion_logs"}
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public';
            """
        ).fetchall()
    existing = {row[0] for row in rows}
    assert expected_tables.issubset(existing)
