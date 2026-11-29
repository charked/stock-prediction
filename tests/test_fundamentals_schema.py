"""Integration tests for Phase 7 point-in-time fundamentals schema."""

from stock_intel.db import get_connection, init_all_schemas


def test_fundamentals_tables_exist() -> None:
    """Verify financial_statements and fundamental_ratios tables exist."""
    applied = init_all_schemas()
    assert "004_fundamentals_schema.sql" in applied

    expected_tables = {"financial_statements", "fundamental_ratios"}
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
