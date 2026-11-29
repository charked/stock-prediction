"""Evidence-backed AI company research report generator with PostgreSQL caching."""

from datetime import date
import json
from typing import Any

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.llm_client import LLMClient, get_llm_client

PROMPT_VERSION = "v1"
SYSTEM_PROMPT = (
    "You are an Indian equity research analyst. Use ONLY the verified JSON evidence provided. "
    "Never invent financial numbers, dates, or URLs. Return JSON with keys: "
    "summary, bull_case, bear_case, risks, invalidation_conditions, citations."
)


def build_company_evidence(
    symbol: str,
    as_of_date: date | None = None,
    config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Retrieve strictly verified point-in-time facts for a company from PostgreSQL."""
    ref_date = as_of_date or date.today()
    with get_connection(config) as conn:
        sec = conn.execute(
            """
            SELECT id, symbol, isin, company_name, sector, series, listing_date
            FROM securities
            WHERE exchange = 'NSE' AND symbol = %s;
            """,
            (symbol.upper(),),
        ).fetchone()
        if sec is None:
            raise ValueError(f"NSE security '{symbol}' not found.")

        sec_id = int(sec[0])
        px = conn.execute(
            """
            SELECT trade_date, close_price::float8, volume
            FROM daily_prices
            WHERE security_id = %s AND trade_date <= %s
            ORDER BY trade_date DESC
            LIMIT 1;
            """,
            (sec_id, ref_date),
        ).fetchone()

        fund = conn.execute(
            """
            SELECT period_end_date, published_at, roe::float8, net_margin::float8,
                   pe_ratio::float8, pb_ratio::float8, debt_to_equity::float8,
                   fundamental_score::float8, sector_rank_pct::float8
            FROM fundamental_ratios
            WHERE security_id = %s AND as_of_date <= %s
            ORDER BY as_of_date DESC
            LIMIT 1;
            """,
            (sec_id, ref_date),
        ).fetchone()

        events = conn.execute(
            """
            SELECT ni.headline, ni.url, ds.name, me.event_type,
                   me.sentiment_label, me.sentiment_score::float8, ni.published_at
            FROM event_securities es
            JOIN market_events me ON me.id = es.event_id
            JOIN news_items ni ON ni.id = me.news_item_id
            JOIN data_sources ds ON ds.id = ni.source_id
            WHERE es.security_id = %s
            ORDER BY ni.published_at DESC NULLS LAST
            LIMIT 10;
            """,
            (sec_id,),
        ).fetchall()

    return {
        "as_of_date": ref_date.isoformat(),
        "security": {
            "id": sec_id,
            "symbol": sec[1],
            "isin": sec[2],
            "company_name": sec[3],
            "sector": sec[4],
            "series": sec[5],
            "listing_date": sec[6].isoformat() if sec[6] else None,
        },
        "latest_price": (
            {
                "trade_date": px[0].isoformat(),
                "close_price": px[1],
                "volume": int(px[2]),
            }
            if px
            else None
        ),
        "fundamentals": (
            {
                "period_end_date": fund[0].isoformat(),
                "published_at": fund[1].isoformat(),
                "roe": fund[2],
                "net_margin": fund[3],
                "pe_ratio": fund[4],
                "pb_ratio": fund[5],
                "debt_to_equity": fund[6],
                "fundamental_score": fund[7],
                "sector_rank_pct": fund[8],
            }
            if fund
            else None
        ),
        "recent_events": [
            {
                "headline": ev[0],
                "url": ev[1],
                "source": ev[2],
                "event_type": ev[3],
                "sentiment": ev[4],
                "sentiment_score": ev[5],
                "published_at": ev[6].isoformat() if ev[6] else None,
            }
            for ev in events
        ],
    }


def generate_company_research_report(
    symbol: str,
    as_of_date: date | None = None,
    llm_client: LLMClient | None = None,
    use_cache: bool = True,
    config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Generate (or return cached) evidence-backed company research report."""
    init_all_schemas(config=config)
    ref_date = as_of_date or date.today()
    evidence = build_company_evidence(symbol, as_of_date=ref_date, config=config)
    sec_id = evidence["security"]["id"]

    if use_cache:
        with get_connection(config) as conn:
            cached = conn.execute(
                """
                SELECT summary, bull_case, bear_case, risks, invalidation_conditions,
                       citations, llm_provider, llm_model
                FROM research_reports
                WHERE security_id = %s AND as_of_date = %s
                  AND report_type = 'COMPANY_BRIEF' AND prompt_version = %s;
                """,
                (sec_id, ref_date, PROMPT_VERSION),
            ).fetchone()
        if cached is not None:
            return {
                "symbol": symbol.upper(),
                "as_of_date": ref_date.isoformat(),
                "cached": True,
                "summary": cached[0],
                "bull_case": cached[1],
                "bear_case": cached[2],
                "risks": cached[3],
                "invalidation_conditions": cached[4],
                "citations": cached[5],
                "llm_provider": cached[6],
                "llm_model": cached[7],
            }

    client = llm_client or get_llm_client()
    output = client.generate_json(SYSTEM_PROMPT, json.dumps(evidence))

    sql = """
        INSERT INTO research_reports (
            security_id, as_of_date, report_type, summary, bull_case,
            bear_case, risks, invalidation_conditions, citations,
            evidence_snapshot, llm_provider, llm_model, prompt_version
        )
        VALUES (%s, %s, 'COMPANY_BRIEF', %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s)
        ON CONFLICT (security_id, as_of_date, report_type, prompt_version) DO UPDATE
        SET summary = EXCLUDED.summary,
            bull_case = EXCLUDED.bull_case,
            bear_case = EXCLUDED.bear_case,
            risks = EXCLUDED.risks,
            invalidation_conditions = EXCLUDED.invalidation_conditions,
            citations = EXCLUDED.citations,
            evidence_snapshot = EXCLUDED.evidence_snapshot,
            llm_provider = EXCLUDED.llm_provider,
            llm_model = EXCLUDED.llm_model;
    """
    with get_connection(config) as conn:
        with conn.transaction():
            conn.execute(
                sql,
                (
                    sec_id,
                    ref_date,
                    output["summary"],
                    output["bull_case"],
                    output["bear_case"],
                    output["risks"],
                    output["invalidation_conditions"],
                    json.dumps(output.get("citations", [])),
                    json.dumps(evidence),
                    client.provider_name,
                    client.model_name,
                    PROMPT_VERSION,
                ),
            )

    return {
        "symbol": symbol.upper(),
        "as_of_date": ref_date.isoformat(),
        "cached": False,
        "summary": output["summary"],
        "bull_case": output["bull_case"],
        "bear_case": output["bear_case"],
        "risks": output["risks"],
        "invalidation_conditions": output["invalidation_conditions"],
        "citations": output.get("citations", []),
        "llm_provider": client.provider_name,
        "llm_model": client.model_name,
    }
