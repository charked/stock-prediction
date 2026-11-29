"""Database connection and schema helpers for PostgreSQL."""

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg

from stock_intel.config import DatabaseConfig, PROJECT_ROOT

DEFAULT_SCHEMA_PATH = PROJECT_ROOT / "sql" / "001_initial_schema.sql"
DEFAULT_SQL_DIR = PROJECT_ROOT / "sql"


@contextmanager
def get_connection(config: DatabaseConfig | None = None) -> Iterator[psycopg.Connection]:
    """Open and yield a PostgreSQL connection, closing it automatically on exit."""
    db_config = config or DatabaseConfig.from_env()
    conn = psycopg.connect(db_config.to_conninfo())
    try:
        yield conn
    finally:
        conn.close()


def check_database_health() -> str:
    """Verify PostgreSQL connectivity and return the server version string."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version();")
            row = cur.fetchone()
            assert row is not None
            return str(row[0])


def init_schema(
    schema_path: Path | None = None,
    config: DatabaseConfig | None = None,
) -> None:
    """Apply an idempotent SQL schema script inside a transaction."""
    path = schema_path or DEFAULT_SCHEMA_PATH
    sql = path.read_text(encoding="utf-8")
    with get_connection(config) as conn:
        with conn.transaction():
            conn.execute(sql)


def init_all_schemas(
    sql_dir: Path | None = None,
    config: DatabaseConfig | None = None,
) -> list[str]:
    """Apply all *.sql schema files in sorted filename order."""
    directory = sql_dir or DEFAULT_SQL_DIR
    files = sorted(directory.glob("*.sql"))
    applied: list[str] = []
    with get_connection(config) as conn:
        with conn.transaction():
            for path in files:
                conn.execute(path.read_text(encoding="utf-8"))
                applied.append(path.name)
    return applied

