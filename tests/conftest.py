"""Pytest session setup: isolate tests to stock_intel_test DB and seed deterministic data."""

from datetime import date, timedelta
from decimal import Decimal
import os
from typing import Iterator

import numpy as np
import psycopg
import pytest

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.repositories import upsert_data_source, upsert_security

TEST_DB_NAME = "stock_intel_test"


def _ensure_test_database() -> None:
    os.environ["POSTGRES_DB"] = TEST_DB_NAME
    base_cfg = DatabaseConfig.from_env()
    admin_conninfo = (
        f"host={base_cfg.host} port={base_cfg.port} "
        f"dbname=postgres user={base_cfg.user} password={base_cfg.password}"
    )
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s;",
            (TEST_DB_NAME,),
        ).fetchone()
        if not exists:
            conn.execute(f"CREATE DATABASE {TEST_DB_NAME};")


def _seed_deterministic_test_data() -> None:
    """Populate stock_intel_test with deterministic 650-day sample data if empty."""
    with get_connection() as conn:
        cnt_row = conn.execute("SELECT COUNT(*) FROM daily_prices;").fetchone()
        if cnt_row is not None and cnt_row[0] > 0:
            return

    source_id = upsert_data_source(
        name="test_seed",
        source_type="seed",
        notes="Deterministic test fixture data",
    )

    samples = [
        ("RELIANCE", "INE002A01018", "Reliance Industries Limited", "Energy", 1300.0, 56.3, 0.089, 0.076, 23.1),
        ("TCS", "INE467B01029", "Tata Consultancy Services Limited", "Technology", 2400.0, 80.2, 0.459, 0.184, 18.9),
        ("HDFCBANK", "INE040A01034", "HDFC Bank Limited", "Financial Services", 850.0, 67.0, 0.086, 0.282, 18.7),
        ("INFY", "INE009A01021", "Infosys Limited", "Technology", 1150.0, 80.2, 0.338, 0.164, None),
        ("ICICIBANK", "INE090A01021", "ICICI Bank Limited", "Financial Services", 1550.0, 73.9, 0.149, 0.243, 21.3),
    ]

    sec_ids: dict[str, int] = {}
    for sym, isin, name, sector, *_ in samples:
        sec_ids[sym] = upsert_security(
            symbol=sym,
            isin=isin,
            company_name=name,
            sector=sector,
            source_id=source_id,
        )

    with get_connection() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE securities SET series = 'EQ', is_eligible = TRUE WHERE exchange = 'NSE';"
            )
            nifty_row = conn.execute(
                """
                INSERT INTO securities (
                    symbol, company_name, exchange, instrument_type,
                    series, is_eligible, source_id
                )
                VALUES ('NIFTY50', 'Nifty 50 Index', 'NSE_INDEX', 'INDEX', 'IDX', FALSE, %s)
                ON CONFLICT (exchange, symbol) DO UPDATE SET updated_at = NOW()
                RETURNING id;
                """,
                (source_id,),
            ).fetchone()
            assert nifty_row is not None
            sec_ids["NIFTY50"] = int(nifty_row[0])

    # Generate 700 weekdays ending 2026-11-27.
    end_dt = date(2026, 11, 27)
    trading_days: list[date] = []
    cur_dt = end_dt - timedelta(days=1050)
    while cur_dt <= end_dt:
        if cur_dt.weekday() < 5:
            trading_days.append(cur_dt)
        cur_dt += timedelta(days=1)
    trading_days = trading_days[-700:]

    rng = np.random.default_rng(42)
    price_rows: list[tuple[object, ...]] = []
    for sym, base_px in [(s[0], s[4]) for s in samples] + [("NIFTY50", 24000.0)]:
        sid = sec_ids[sym]
        rets = rng.normal(0.0004, 0.012, size=len(trading_days))
        px_series = base_px * np.cumprod(1.0 + rets)
        for dt, close_v in zip(trading_days, px_series):
            c = Decimal(str(round(float(close_v), 2)))
            price_rows.append((sid, dt, c, c, c, c, c, 1_000_000, source_id))

    with get_connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO daily_prices (
                        security_id, trade_date, open_price, high_price, low_price,
                        close_price, adj_close, volume, source_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (security_id, trade_date) DO NOTHING;
                    """,
                    price_rows,
                )

            for sym, _, _, _, _, score, roe, margin, pe in samples:
                conn.execute(
                    """
                    INSERT INTO fundamental_ratios (
                        security_id, as_of_date, period_end_date, published_at,
                        roe, net_margin, pe_ratio, fundamental_score, sector_rank_pct
                    )
                    VALUES (%s, '2026-11-29', '2026-03-31', '2026-05-30', %s, %s, %s, %s, 0.5)
                    ON CONFLICT (security_id, as_of_date) DO NOTHING;
                    """,
                    (sec_ids[sym], roe, margin, pe, score),
                )

            news_row = conn.execute(
                """
                INSERT INTO news_items (
                    source_id, url, headline, summary, published_at, is_official_filing
                )
                VALUES (%s, 'https://example.com/test-news-1', 'TCS and Reliance report steady quarter',
                        'Test summary', NOW(), FALSE)
                ON CONFLICT (url) DO NOTHING
                RETURNING id;
                """,
                (source_id,),
            ).fetchone()
            if news_row is not None:
                ev_row = conn.execute(
                    """
                    INSERT INTO market_events (
                        news_item_id, event_type, category, sentiment_label,
                        sentiment_score, impact_direction, model_version
                    )
                    VALUES (%s, 'EARNINGS', 'MARKET_NEWS', 'positive', 0.8, 'positive', 'rule_baseline_v1')
                    RETURNING id;
                    """,
                    (int(news_row[0]),),
                ).fetchone()
                if ev_row is not None:
                    for sym in ("TCS", "RELIANCE"):
                        conn.execute(
                            """
                            INSERT INTO event_securities (event_id, security_id, relevance_score, match_method)
                            VALUES (%s, %s, 1.0, 'seed')
                            ON CONFLICT DO NOTHING;
                            """,
                            (int(ev_row[0]), sec_ids[sym]),
                        )


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database() -> Iterator[None]:
    """Ensure all pytest tests run against stock_intel_test, never production DB."""
    _ensure_test_database()
    init_all_schemas()
    _seed_deterministic_test_data()
    yield
