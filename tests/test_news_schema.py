"""Integration tests for Phase 8 news and market events schema."""

from stock_intel.db import get_connection, init_all_schemas


def test_news_and_events_tables_exist() -> None:
    """Verify news_items, market_events, and event_securities tables exist."""
    applied = init_all_schemas()
    assert "005_news_events_schema.sql" in applied

    expected_tables = {"news_items", "market_events", "event_securities"}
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
