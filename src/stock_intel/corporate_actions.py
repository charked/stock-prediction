"""Deterministic split/bonus price adjustment helpers."""

from datetime import date
from decimal import Decimal

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection


def compute_adjusted_close_series(
    prices: list[tuple[date, float]],
    splits: list[tuple[date, float]],
) -> list[tuple[date, float]]:
    """Backward-adjust raw close prices for splits/bonuses (trade_date < ex_date)."""
    ordered_prices = sorted(prices, key=lambda x: x[0])
    valid_splits = [(ex_dt, factor) for ex_dt, factor in splits if factor > 0]

    adjusted: list[tuple[date, float]] = []
    for trade_dt, raw_close in ordered_prices:
        cumulative_factor = 1.0
        for ex_dt, factor in valid_splits:
            if trade_dt < ex_dt:
                cumulative_factor *= factor
        adjusted.append((trade_dt, round(raw_close / cumulative_factor, 4)))
    return adjusted


def recompute_split_adjusted_close(
    security_id: int,
    config: DatabaseConfig | None = None,
) -> int:
    """Recompute daily_prices.adj_close from raw close_price and corporate_actions."""
    with get_connection(config) as conn:
        px_rows = conn.execute(
            """
            SELECT trade_date, close_price::float8
            FROM daily_prices
            WHERE security_id = %s
            ORDER BY trade_date ASC;
            """,
            (security_id,),
        ).fetchall()
        if not px_rows:
            return 0

        split_rows = conn.execute(
            """
            SELECT ex_date, (ratio_numerator / ratio_denominator)::float8 AS factor
            FROM corporate_actions
            WHERE security_id = %s
              AND action_type IN ('SPLIT', 'BONUS')
              AND ratio_numerator > 0
              AND ratio_denominator > 0;
            """,
            (security_id,),
        ).fetchall()

    prices = [(r[0], float(r[1])) for r in px_rows]
    splits = [(r[0], float(r[1])) for r in split_rows]
    adjusted = compute_adjusted_close_series(prices, splits)

    with get_connection(config) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    UPDATE daily_prices
                    SET adj_close = %s
                    WHERE security_id = %s AND trade_date = %s;
                    """,
                    [(Decimal(str(adj)), security_id, dt) for dt, adj in adjusted],
                )
    return len(adjusted)
