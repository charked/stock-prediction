"""Immutable prediction ledger: record recommendations, decisions, and outcomes."""

from datetime import date
import json
from typing import Any

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection, init_all_schemas


def record_recommendation(
    rec: dict[str, Any],
    config: DatabaseConfig | None = None,
) -> int:
    """Append a recommendation permanently to the ledger and return its id."""
    init_all_schemas(config=config)
    with get_connection(config) as conn:
        with conn.transaction():
            sec_row = conn.execute(
                "SELECT id FROM securities WHERE exchange = 'NSE' AND symbol = %s;",
                (rec["symbol"],),
            ).fetchone()
            if sec_row is None:
                raise ValueError(f"Security '{rec['symbol']}' not found.")
            sec_id = int(sec_row[0])

            row = conn.execute(
                """
                INSERT INTO recommendations (
                    security_id, prediction_date, reference_price, horizon_days,
                    expected_return, prob_positive, prob_outperform, category,
                    composite_score, model_version, data_as_of, payload
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id;
                """,
                (
                    sec_id,
                    date.fromisoformat(str(rec["reference_date"])),
                    rec["reference_price"],
                    int(rec["horizon_days"]),
                    rec["expected_return"],
                    rec["prob_positive"],
                    rec.get("prob_outperform_benchmark"),
                    rec["category"],
                    rec["composite_score"],
                    rec["model_version"],
                    date.fromisoformat(str(rec["data_as_of"])),
                    json.dumps(rec),
                ),
            ).fetchone()
            assert row is not None
            return int(row[0])


def record_user_decision(
    recommendation_id: int,
    decision: str,
    notes: str | None = None,
    config: DatabaseConfig | None = None,
) -> int:
    """Record a user decision for an existing recommendation."""
    with get_connection(config) as conn:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO user_decisions (recommendation_id, decision, notes)
                VALUES (%s, %s, %s)
                RETURNING id;
                """,
                (recommendation_id, decision.upper(), notes),
            ).fetchone()
            assert row is not None
            return int(row[0])


def evaluate_matured_predictions(
    as_of_date: date | None = None,
    config: DatabaseConfig | None = None,
) -> dict[str, int]:
    """Evaluate all un-evaluated recommendations whose trading-session horizon has matured."""
    init_all_schemas(config=config)
    ref_date = as_of_date or date.today()

    with get_connection(config) as conn:
        pending = conn.execute(
            """
            SELECT r.id, r.security_id, r.prediction_date, r.horizon_days,
                   r.expected_return::float8, r.composite_score::float8
            FROM recommendations r
            LEFT JOIN prediction_outcomes po ON po.recommendation_id = r.id
            WHERE po.id IS NULL;
            """
        ).fetchall()

        nifty_row = conn.execute(
            "SELECT id FROM securities WHERE exchange = 'NSE_INDEX' AND symbol = 'NIFTY50';"
        ).fetchone()
        nifty_id = int(nifty_row[0]) if nifty_row else None

    evaluated = 0
    still_pending = 0

    for rec_id, sec_id, pred_date, horizon_days, exp_return, comp_score in pending:
        with get_connection(config) as conn:
            with conn.transaction():
                entry_row = conn.execute(
                    """
                    SELECT COALESCE(adj_close, close_price)::float8
                    FROM daily_prices
                    WHERE security_id = %s AND trade_date <= %s
                    ORDER BY trade_date DESC
                    LIMIT 1;
                    """,
                    (sec_id, pred_date),
                ).fetchone()

                exit_row = conn.execute(
                    """
                    SELECT trade_date, COALESCE(adj_close, close_price)::float8
                    FROM daily_prices
                    WHERE security_id = %s AND trade_date > %s AND trade_date <= %s
                    ORDER BY trade_date ASC
                    OFFSET %s LIMIT 1;
                    """,
                    (sec_id, pred_date, ref_date, int(horizon_days) - 1),
                ).fetchone()

                if entry_row is None or exit_row is None:
                    still_pending += 1
                    continue

                entry_px = float(entry_row[0])
                maturity_date, exit_px = exit_row[0], float(exit_row[1])
                actual_ret = (exit_px / entry_px) - 1.0

                bench_ret: float | None = None
                excess_ret: float | None = None
                if nifty_id is not None:
                    b_entry = conn.execute(
                        """
                        SELECT COALESCE(adj_close, close_price)::float8
                        FROM daily_prices
                        WHERE security_id = %s AND trade_date <= %s
                        ORDER BY trade_date DESC LIMIT 1;
                        """,
                        (nifty_id, pred_date),
                    ).fetchone()
                    b_exit = conn.execute(
                        """
                        SELECT COALESCE(adj_close, close_price)::float8
                        FROM daily_prices
                        WHERE security_id = %s AND trade_date <= %s
                        ORDER BY trade_date DESC LIMIT 1;
                        """,
                        (nifty_id, maturity_date),
                    ).fetchone()
                    if b_entry and b_exit:
                        bench_ret = (float(b_exit[0]) / float(b_entry[0])) - 1.0
                        excess_ret = actual_ret - bench_ret

                if exp_return is not None:
                    directional_hit = (actual_ret > 0.0) == (float(exp_return) > 0.0)
                else:
                    directional_hit = (actual_ret > 0.0) == (float(comp_score) >= 60.0)

                conn.execute(
                    """
                    INSERT INTO prediction_outcomes (
                        recommendation_id, maturity_date, exit_price, actual_return,
                        benchmark_return, excess_return, directional_hit
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (recommendation_id) DO NOTHING;
                    """,
                    (
                        rec_id,
                        maturity_date,
                        round(exit_px, 4),
                        round(actual_ret, 6),
                        round(bench_ret, 6) if bench_ret is not None else None,
                        round(excess_ret, 6) if excess_ret is not None else None,
                        directional_hit,
                    ),
                )
            evaluated += 1

    return {"evaluated": evaluated, "still_pending": still_pending}
