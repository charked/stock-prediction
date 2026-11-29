"""Integration tests for PostgreSQL connectivity."""

from stock_intel.db import check_database_health, get_connection


def test_select_one() -> None:
    """Verify basic SQL query execution against PostgreSQL."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
            result = cur.fetchone()
            assert result == (1,)


def test_database_version() -> None:
    """Verify check_database_health returns a PostgreSQL version string."""
    version = check_database_health()
    assert "PostgreSQL" in version
