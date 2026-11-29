"""Multi-year sample backfill for NSE equities, corporate actions, and Nifty 50 benchmark."""

from datetime import date, datetime, timezone
from decimal import Decimal
import time

import pandas as pd
import yfinance as yf

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.repositories import upsert_data_source

SAMPLE_EQUITIES = ("RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK")
BENCHMARK_SYMBOL = "NIFTY50"
BENCHMARK_YF_TICKER = "^NSEI"


def ensure_benchmark_security(
    source_id: int,
    config: DatabaseConfig | None = None,
) -> int:
    """Ensure the Nifty 50 benchmark index exists in securities and return its id."""
    sql = """
        INSERT INTO securities (
            symbol, company_name, exchange, instrument_type,
            series, is_eligible, source_id
        )
        VALUES (%s, %s, 'NSE_INDEX', 'INDEX', 'IDX', FALSE, %s)
        ON CONFLICT (exchange, symbol) DO UPDATE
        SET company_name = EXCLUDED.company_name,
            updated_at = NOW()
        RETURNING id;
    """
    with get_connection(config) as conn:
        with conn.transaction():
            row = conn.execute(
                sql, (BENCHMARK_SYMBOL, "Nifty 50 Index", source_id)
            ).fetchone()
            assert row is not None
            return int(row[0])


def _get_nse_security_id(
    symbol: str,
    config: DatabaseConfig | None = None,
) -> int:
    with get_connection(config) as conn:
        row = conn.execute(
            "SELECT id FROM securities WHERE exchange = 'NSE' AND symbol = %s;",
            (symbol,),
        ).fetchone()
    if row is None:
        raise ValueError(f"Security '{symbol}' not found in securities table.")
    return int(row[0])


def backfill_symbol_from_yfinance(
    yf_ticker: str,
    security_id: int,
    source_id: int,
    period: str = "3y",
    config: DatabaseConfig | None = None,
) -> dict[str, int]:
    """Fetch OHLCV and corporate actions from yfinance and store in PostgreSQL."""
    ticker = yf.Ticker(yf_ticker)
    df = ticker.history(period=period, auto_adjust=False, actions=True)
    if df.empty:
        return {"price_rows": 0, "action_rows": 0}

    price_params: list[tuple[object, ...]] = []
    action_params: list[tuple[object, ...]] = []

    for idx, row in df.iterrows():
        trade_dt: date = idx.date() if hasattr(idx, "date") else pd.Timestamp(idx).date()
        open_v = row.get("Open")
        high_v = row.get("High")
        low_v = row.get("Low")
        close_v = row.get("Close")
        adj_v = row.get("Adj Close")
        vol_v = row.get("Volume")

        if pd.isna(open_v) or pd.isna(high_v) or pd.isna(low_v) or pd.isna(close_v):
            continue

        open_d = Decimal(str(round(float(open_v), 4)))
        high_d = Decimal(str(round(float(high_v), 4)))
        low_d = Decimal(str(round(float(low_v), 4)))
        close_d = Decimal(str(round(float(close_v), 4)))
        adj_d = None if pd.isna(adj_v) else Decimal(str(round(float(adj_v), 4)))
        volume_i = 0 if pd.isna(vol_v) else max(0, int(vol_v))

        if open_d <= 0 or high_d <= 0 or low_d <= 0 or close_d <= 0 or high_d < low_d:
            continue

        price_params.append(
            (
                security_id,
                trade_dt,
                open_d,
                high_d,
                low_d,
                close_d,
                adj_d,
                volume_i,
                source_id,
            )
        )

        div_v = row.get("Dividends", 0.0)
        if not pd.isna(div_v) and float(div_v) > 0:
            action_params.append(
                (
                    security_id,
                    trade_dt,
                    "DIVIDEND",
                    None,
                    None,
                    Decimal(str(round(float(div_v), 4))),
                    f"yfinance {yf_ticker}",
                    source_id,
                )
            )

        split_v = row.get("Stock Splits", 0.0)
        if not pd.isna(split_v) and float(split_v) > 0:
            action_params.append(
                (
                    security_id,
                    trade_dt,
                    "SPLIT",
                    Decimal(str(round(float(split_v), 4))),
                    Decimal("1"),
                    None,
                    f"yfinance {yf_ticker}",
                    source_id,
                )
            )

    price_sql = """
        INSERT INTO daily_prices (
            security_id, trade_date, open_price, high_price, low_price,
            close_price, adj_close, volume, source_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (security_id, trade_date) DO UPDATE
        SET adj_close = COALESCE(daily_prices.adj_close, EXCLUDED.adj_close);
    """
    action_sql = """
        INSERT INTO corporate_actions (
            security_id, ex_date, action_type, ratio_numerator,
            ratio_denominator, cash_amount, notes, source_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (security_id, ex_date, action_type) DO UPDATE
        SET ratio_numerator = EXCLUDED.ratio_numerator,
            ratio_denominator = EXCLUDED.ratio_denominator,
            cash_amount = EXCLUDED.cash_amount,
            notes = EXCLUDED.notes;
    """

    with get_connection(config) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                if price_params:
                    cur.executemany(price_sql, price_params)
                if action_params:
                    cur.executemany(action_sql, action_params)

    return {"price_rows": len(price_params), "action_rows": len(action_params)}


def run_sample_backfill(
    period: str = "3y",
    delay_seconds: float = 0.5,
    config: DatabaseConfig | None = None,
) -> dict[str, dict[str, int]]:
    """Backfill 3y daily prices and corporate actions for 5 sample equities + Nifty 50."""
    init_all_schemas(config=config)
    started_at = datetime.now(timezone.utc)
    source_id = upsert_data_source(
        name="yfinance_personal_research",
        source_type="unofficial_api",
        base_url="https://finance.yahoo.com/",
        notes="Personal research backfill (splits/dividends/adj_close; never overwrites NSE raw OHLCV)",
        config=config,
    )

    results: dict[str, dict[str, int]] = {}
    total_rows = 0

    for idx, symbol in enumerate(SAMPLE_EQUITIES):
        if idx > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)
        sec_id = _get_nse_security_id(symbol, config=config)
        res = backfill_symbol_from_yfinance(
            yf_ticker=f"{symbol}.NS",
            security_id=sec_id,
            source_id=source_id,
            period=period,
            config=config,
        )
        results[symbol] = res
        total_rows += res["price_rows"]

    if delay_seconds > 0:
        time.sleep(delay_seconds)
    nifty_id = ensure_benchmark_security(source_id=source_id, config=config)
    nifty_res = backfill_symbol_from_yfinance(
        yf_ticker=BENCHMARK_YF_TICKER,
        security_id=nifty_id,
        source_id=source_id,
        period=period,
        config=config,
    )
    results[BENCHMARK_SYMBOL] = nifty_res
    total_rows += nifty_res["price_rows"]

    with get_connection(config) as conn:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO ingestion_logs (
                    source_id, run_name, target_date, status,
                    rows_processed, started_at, finished_at
                )
                VALUES (%s, 'sample_yfinance_backfill', CURRENT_DATE, 'SUCCESS', %s, %s, NOW());
                """,
                (source_id, total_rows, started_at),
            )

    return results
