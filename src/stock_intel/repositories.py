"""Data access functions for data_sources and securities tables."""

from typing import Any

from psycopg.rows import dict_row

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection


def upsert_data_source(
    name: str,
    source_type: str,
    base_url: str | None = None,
    notes: str | None = None,
    config: DatabaseConfig | None = None,
) -> int:
    """Insert or update a data source record and return its id."""
    sql = """
        INSERT INTO data_sources (name, source_type, base_url, notes)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (name) DO UPDATE
        SET source_type = EXCLUDED.source_type,
            base_url = EXCLUDED.base_url,
            notes = EXCLUDED.notes
        RETURNING id;
    """
    with get_connection(config) as conn:
        with conn.transaction():
            row = conn.execute(sql, (name, source_type, base_url, notes)).fetchone()
            assert row is not None
            return int(row[0])


def upsert_security(
    symbol: str,
    company_name: str,
    isin: str | None = None,
    exchange: str = "NSE",
    instrument_type: str = "EQUITY",
    sector: str | None = None,
    source_id: int | None = None,
    config: DatabaseConfig | None = None,
) -> int:
    """Insert or update a security by (exchange, symbol) and return its id."""
    sql = """
        INSERT INTO securities (
            symbol, isin, company_name, exchange, instrument_type, sector, source_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (exchange, symbol) DO UPDATE
        SET isin = COALESCE(EXCLUDED.isin, securities.isin),
            company_name = EXCLUDED.company_name,
            instrument_type = EXCLUDED.instrument_type,
            sector = COALESCE(EXCLUDED.sector, securities.sector),
            source_id = COALESCE(EXCLUDED.source_id, securities.source_id),
            updated_at = NOW()
        RETURNING id;
    """
    with get_connection(config) as conn:
        with conn.transaction():
            row = conn.execute(
                sql,
                (symbol, isin, company_name, exchange, instrument_type, sector, source_id),
            ).fetchone()
            assert row is not None
            return int(row[0])


def list_securities(
    exchange: str = "NSE",
    instrument_type: str | None = None,
    config: DatabaseConfig | None = None,
) -> list[dict[str, Any]]:
    """Return securities filtered by exchange and optional instrument_type."""
    with get_connection(config) as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if instrument_type is None:
                cur.execute(
                    """
                    SELECT id, symbol, isin, company_name, exchange, instrument_type, sector, is_active
                    FROM securities
                    WHERE exchange = %s
                    ORDER BY symbol;
                    """,
                    (exchange,),
                )
            else:
                cur.execute(
                    """
                    SELECT id, symbol, isin, company_name, exchange, instrument_type, sector, is_active
                    FROM securities
                    WHERE exchange = %s AND instrument_type = %s
                    ORDER BY symbol;
                    """,
                    (exchange, instrument_type),
                )
            return list(cur.fetchall())
