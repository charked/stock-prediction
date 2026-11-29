"""FastAPI backend serving market overview, stock research, and prediction ledger."""

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from stock_intel.config import PROJECT_ROOT
from stock_intel.db import check_database_health, get_connection
from stock_intel.ledger import record_user_decision
from stock_intel.model_lifecycle import generate_weekly_performance_report
from stock_intel.recommendations import generate_recommendation
from stock_intel.research_agent import (
    PROMPT_VERSION,
    build_company_evidence,
    generate_company_research_report,
)

app = FastAPI(
    title="Indian Stock Market Investment Intelligence API",
    version="0.1.0",
    description="Research and decision-support API for NSE equities (no trade execution).",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class DecisionRequest(BaseModel):
    """Payload for recording a user decision on a recommendation."""

    decision: str
    notes: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    """Check API and PostgreSQL health."""
    return {"status": "ok", "database": check_database_health().split()[0]}


@app.get("/api/overview")
def market_overview() -> dict[str, Any]:
    """Return Nifty 50 summary, top fundamental stocks, and recent news events."""
    with get_connection() as conn:
        nifty = conn.execute(
            """
            SELECT dp.trade_date, dp.close_price::float8
            FROM daily_prices dp
            JOIN securities s ON s.id = dp.security_id
            WHERE s.exchange = 'NSE_INDEX' AND s.symbol = 'NIFTY50'
            ORDER BY dp.trade_date DESC
            LIMIT 2;
            """
        ).fetchall()

        top_fundamentals = conn.execute(
            """
            SELECT DISTINCT ON (s.symbol)
                   s.symbol, s.company_name, s.sector,
                   fr.fundamental_score::float8, fr.roe::float8, fr.pe_ratio::float8
            FROM fundamental_ratios fr
            JOIN securities s ON s.id = fr.security_id
            ORDER BY s.symbol, fr.as_of_date DESC;
            """
        ).fetchall()

        recent_news = conn.execute(
            """
            SELECT ni.headline, ni.url, ds.name, me.event_type,
                   me.sentiment_label, me.sentiment_score::float8, ni.published_at
            FROM market_events me
            JOIN news_items ni ON ni.id = me.news_item_id
            JOIN data_sources ds ON ds.id = ni.source_id
            ORDER BY ni.published_at DESC NULLS LAST, me.id DESC
            LIMIT 15;
            """
        ).fetchall()

    nifty_latest = None
    if nifty:
        latest_dt, latest_px = nifty[0][0], float(nifty[0][1])
        prev_px = float(nifty[1][1]) if len(nifty) > 1 else latest_px
        chg_pct = ((latest_px / prev_px) - 1.0) * 100.0 if prev_px > 0 else 0.0
        nifty_latest = {
            "trade_date": latest_dt.isoformat(),
            "close_price": latest_px,
            "daily_change_pct": round(chg_pct, 2),
        }

    return {
        "nifty50": nifty_latest,
        "top_stocks": sorted(
            [
                {
                    "symbol": r[0],
                    "company_name": r[1],
                    "sector": r[2],
                    "fundamental_score": r[3],
                    "roe": r[4],
                    "pe_ratio": r[5],
                }
                for r in top_fundamentals
            ],
            key=lambda x: x["fundamental_score"] or 0.0,
            reverse=True,
        ),
        "recent_news": [
            {
                "headline": r[0],
                "url": r[1],
                "source": r[2],
                "event_type": r[3],
                "sentiment_label": r[4],
                "sentiment_score": r[5],
                "published_at": r[6].isoformat() if r[6] else None,
            }
            for r in recent_news
        ],
    }


@app.get("/api/stocks")
def list_stocks(
    q: str | None = Query(default=None),
    sector: str | None = Query(default=None),
    eligible_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    """Search and filter covered NSE equities."""
    clauses = ["s.exchange = 'NSE'"]
    params: list[Any] = []

    if eligible_only:
        clauses.append("s.is_eligible = TRUE")
    if q:
        clauses.append("(s.symbol ILIKE %s OR s.company_name ILIKE %s)")
        like = f"%{q.strip()}%"
        params.extend([like, like])
    if sector:
        clauses.append("s.sector = %s")
        params.append(sector.strip())

    where_sql = " AND ".join(clauses)
    params.append(limit)

    sql = f"""
        SELECT s.symbol, s.company_name, s.series, s.sector, s.is_eligible,
               fr.fundamental_score::float8
        FROM securities s
        LEFT JOIN LATERAL (
            SELECT fundamental_score
            FROM fundamental_ratios
            WHERE security_id = s.id
            ORDER BY as_of_date DESC
            LIMIT 1
        ) fr ON TRUE
        WHERE {where_sql}
        ORDER BY fr.fundamental_score DESC NULLS LAST, s.symbol ASC
        LIMIT %s;
    """
    with get_connection() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()

    return [
        {
            "symbol": r[0],
            "company_name": r[1],
            "series": r[2],
            "sector": r[3],
            "is_eligible": bool(r[4]),
            "fundamental_score": r[5],
        }
        for r in rows
    ]


@app.get("/api/stocks/{symbol}")
def stock_detail(
    symbol: str,
    horizon: int = Query(default=63),
) -> dict[str, Any]:
    """Return research view: evidence, 90d prices, cached report, and recommendation."""
    if horizon not in (63, 126, 252):
        raise HTTPException(status_code=400, detail="horizon must be 63, 126, or 252.")
    sym = symbol.strip().upper()
    try:
        evidence = build_company_evidence(sym)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    sec_id = evidence["security"]["id"]
    with get_connection() as conn:
        px_rows = conn.execute(
            """
            SELECT trade_date, open_price::float8, high_price::float8,
                   low_price::float8, close_price::float8, volume
            FROM daily_prices
            WHERE security_id = %s
            ORDER BY trade_date DESC
            LIMIT 90;
            """,
            (sec_id,),
        ).fetchall()

        cached_report = conn.execute(
            """
            SELECT as_of_date, summary, bull_case, bear_case, risks,
                   invalidation_conditions, citations, llm_provider, llm_model
            FROM research_reports
            WHERE security_id = %s AND report_type = 'COMPANY_BRIEF' AND prompt_version = %s
            ORDER BY as_of_date DESC
            LIMIT 1;
            """,
            (sec_id, PROMPT_VERSION),
        ).fetchone()

    price_history = [
        {
            "trade_date": r[0].isoformat(),
            "open": r[1],
            "high": r[2],
            "low": r[3],
            "close": r[4],
            "volume": int(r[5]),
        }
        for r in reversed(px_rows)
    ]

    report = (
        {
            "symbol": sym,
            "as_of_date": cached_report[0].isoformat(),
            "cached": True,
            "summary": cached_report[1],
            "bull_case": cached_report[2],
            "bear_case": cached_report[3],
            "risks": cached_report[4],
            "invalidation_conditions": cached_report[5],
            "citations": cached_report[6],
            "llm_provider": cached_report[7],
            "llm_model": cached_report[8],
        }
        if cached_report
        else None
    )

    recommendation = None
    try:
        recommendation = generate_recommendation(sym, horizon_days=horizon)
    except ValueError:
        recommendation = None

    return {
        "evidence": evidence,
        "price_history": price_history,
        "research_report": report,
        "recommendation": recommendation,
    }


@app.post("/api/stocks/{symbol}/report")
def generate_stock_report(symbol: str) -> dict[str, Any]:
    """Generate or refresh an evidence-backed AI research report on demand."""
    sym = symbol.strip().upper()
    try:
        return generate_company_research_report(sym, use_cache=False)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/ledger")
def get_ledger(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    """Return historical recommendations, latest decisions, outcomes, and weekly summary."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT r.id, s.symbol, r.prediction_date, r.reference_price::float8,
                   r.horizon_days, r.expected_return::float8, r.category,
                   r.composite_score::float8, r.model_version,
                   po.maturity_date, po.actual_return::float8,
                   po.excess_return::float8, po.directional_hit,
                   ud.decision
            FROM recommendations r
            JOIN securities s ON s.id = r.security_id
            LEFT JOIN prediction_outcomes po ON po.recommendation_id = r.id
            LEFT JOIN LATERAL (
                SELECT decision
                FROM user_decisions
                WHERE recommendation_id = r.id
                ORDER BY decided_at DESC
                LIMIT 1
            ) ud ON TRUE
            ORDER BY r.id DESC
            LIMIT %s;
            """,
            (limit,),
        ).fetchall()

    items = [
        {
            "id": int(r[0]),
            "symbol": r[1],
            "prediction_date": r[2].isoformat(),
            "reference_price": r[3],
            "horizon_days": int(r[4]),
            "expected_return": r[5],
            "category": r[6],
            "composite_score": r[7],
            "model_version": r[8],
            "maturity_date": r[9].isoformat() if r[9] else None,
            "actual_return": r[10],
            "excess_return": r[11],
            "directional_hit": r[12],
            "user_decision": r[13],
        }
        for r in rows
    ]

    return {
        "summary": generate_weekly_performance_report(),
        "items": items,
    }


@app.post("/api/ledger/{recommendation_id}/decision")
def post_decision(recommendation_id: int, body: DecisionRequest) -> dict[str, Any]:
    """Record a user decision on a historical recommendation."""
    try:
        dec_id = record_user_decision(
            recommendation_id=recommendation_id,
            decision=body.decision,
            notes=body.notes,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"decision_id": dec_id, "status": "recorded"}


FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/", include_in_schema=False)
    def serve_dashboard() -> FileResponse:
        """Serve the built React dashboard at http://localhost:8000/."""
        return FileResponse(FRONTEND_DIST / "index.html")
