"""Point-in-time financial statement ingestion, ratio calculation, and sector scoring."""

from datetime import date, timedelta
from decimal import Decimal
import json
import time
from typing import Any

import pandas as pd
import yfinance as yf

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.repositories import upsert_data_source
from stock_intel.sample_backfill import SAMPLE_EQUITIES

QUARTERLY_PUBLISH_LAG_DAYS = 45
ANNUAL_PUBLISH_LAG_DAYS = 60

FALLBACK_SECTORS: dict[str, str] = {
    "RELIANCE": "Energy",
    "TCS": "IT",
    "HDFCBANK": "Financial Services",
    "INFY": "IT",
    "ICICIBANK": "Financial Services",
}


def _pick_value(df: pd.DataFrame, col: Any, candidates: tuple[str, ...]) -> Decimal | None:
    """Return the first non-null numeric value matching any candidate row label."""
    if df is None or df.empty or col not in df.columns:
        return None
    for label in candidates:
        if label in df.index:
            val = df.at[label, col]
            if not pd.isna(val):
                return Decimal(str(round(float(val), 4)))
    return None


def _safe_div(num: Decimal | None, den: Decimal | None) -> Decimal | None:
    """Safely divide two Decimals, returning None if either is missing or den <= 0."""
    if num is None or den is None or den <= 0:
        return None
    return num / den


def _extract_statement_rows(
    income_df: pd.DataFrame,
    balance_df: pd.DataFrame,
    cashflow_df: pd.DataFrame,
    period_type: str,
) -> list[dict[str, Any]]:
    """Normalize yfinance income, balance, and cashflow DataFrames by period_end_date."""
    lag_days = (
        QUARTERLY_PUBLISH_LAG_DAYS if period_type == "QUARTERLY" else ANNUAL_PUBLISH_LAG_DAYS
    )
    cols: list[Any] = []
    if income_df is not None and not income_df.empty:
        cols = list(income_df.columns)
    elif balance_df is not None and not balance_df.empty:
        cols = list(balance_df.columns)

    rows: list[dict[str, Any]] = []
    for col in cols:
        period_end = pd.Timestamp(col).date()
        published_at = period_end + timedelta(days=lag_days)

        rev = _pick_value(income_df, col, ("Total Revenue", "Operating Revenue"))
        ebitda = _pick_value(income_df, col, ("EBITDA", "Normalized EBITDA"))
        op_inc = _pick_value(income_df, col, ("Operating Income", "EBIT"))
        net_inc = _pick_value(
            income_df, col, ("Net Income", "Net Income Common Stockholders")
        )
        int_exp = _pick_value(income_df, col, ("Interest Expense",))
        eps = _pick_value(income_df, col, ("Diluted EPS", "Basic EPS"))
        shares = _pick_value(
            income_df, col, ("Diluted Average Shares", "Basic Average Shares")
        )

        tot_assets = _pick_value(balance_df, col, ("Total Assets",))
        tot_equity = _pick_value(
            balance_df,
            col,
            ("Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"),
        )
        tot_debt = _pick_value(balance_df, col, ("Total Debt", "Long Term Debt"))
        cash = _pick_value(
            balance_df,
            col,
            ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"),
        )
        curr_assets = _pick_value(balance_df, col, ("Current Assets",))
        curr_liab = _pick_value(balance_df, col, ("Current Liabilities",))
        if shares is None:
            shares = _pick_value(balance_df, col, ("Ordinary Shares Number", "Share Issued"))

        ocf = _pick_value(
            cashflow_df, col, ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities")
        )
        capex = _pick_value(cashflow_df, col, ("Capital Expenditure",))
        fcf = _pick_value(cashflow_df, col, ("Free Cash Flow",))
        if fcf is None and ocf is not None and capex is not None:
            # yfinance reports capex as negative; if positive, subtract its magnitude.
            fcf = ocf + capex if capex < 0 else ocf - capex

        raw_payload = {
            "period_end_date": period_end.isoformat(),
            "period_type": period_type,
            "revenue": str(rev) if rev is not None else None,
            "net_income": str(net_inc) if net_inc is not None else None,
            "total_equity": str(tot_equity) if tot_equity is not None else None,
            "total_debt": str(tot_debt) if tot_debt is not None else None,
        }

        rows.append(
            {
                "period_end_date": period_end,
                "published_at": published_at,
                "period_type": period_type,
                "revenue": rev,
                "ebitda": ebitda,
                "operating_income": op_inc,
                "net_income": net_inc,
                "interest_expense": abs(int_exp) if int_exp is not None else None,
                "total_assets": tot_assets,
                "total_equity": tot_equity,
                "total_debt": tot_debt,
                "cash_and_equivalents": cash,
                "current_assets": curr_assets,
                "current_liabilities": curr_liab,
                "operating_cash_flow": ocf,
                "capex": capex,
                "free_cash_flow": fcf,
                "diluted_eps": eps,
                "shares_outstanding": shares,
                "raw_payload": json.dumps(raw_payload),
            }
        )
    return rows


def compute_ratios_from_statements(
    latest: dict[str, Any],
    prior_year: dict[str, Any] | None,
    latest_price: Decimal | None,
    reporting_currency: str = "INR",
) -> dict[str, Any]:
    """Compute growth, profitability, health, valuation, and composite score."""
    rev = latest.get("revenue")
    net_inc = latest.get("net_income")
    op_inc = latest.get("operating_income")
    ebitda = latest.get("ebitda")
    int_exp = latest.get("interest_expense")
    equity = latest.get("total_equity")
    debt = latest.get("total_debt")
    cash = latest.get("cash_and_equivalents") or Decimal("0")
    curr_a = latest.get("current_assets")
    curr_l = latest.get("current_liabilities")
    fcf = latest.get("free_cash_flow")
    eps = latest.get("diluted_eps")
    shares = latest.get("shares_outstanding")

    rev_growth = None
    ni_growth = None
    if prior_year is not None:
        prev_rev = prior_year.get("revenue")
        prev_ni = prior_year.get("net_income")
        if rev is not None and prev_rev is not None and prev_rev > 0:
            rev_growth = (rev - prev_rev) / prev_rev
        if net_inc is not None and prev_ni is not None and prev_ni > 0:
            ni_growth = (net_inc - prev_ni) / abs(prev_ni)

    op_margin = _safe_div(op_inc, rev)
    net_margin = _safe_div(net_inc, rev)
    roe = _safe_div(net_inc, equity)
    debt_to_equity = _safe_div(debt, equity) if debt is not None else None
    interest_cov = _safe_div(op_inc, int_exp)
    current_ratio = _safe_div(curr_a, curr_l)
    fcf_margin = _safe_div(fcf, rev)

    roce = None
    if op_inc is not None and equity is not None:
        cap_employed = equity + (debt or Decimal("0"))
        roce = _safe_div(op_inc, cap_employed)

    pe_ratio = None
    pb_ratio = None
    ev_ebitda = None
    # Only compute price-based valuation ratios when statements are in INR (matching NSE prices).
    if latest_price is not None and latest_price > 0 and reporting_currency == "INR":
        if eps is not None and eps > 0:
            pe_ratio = latest_price / eps
        if shares is not None and shares > 0:
            mkt_cap = latest_price * shares
            if equity is not None and equity > 0:
                pb_ratio = mkt_cap / equity
            if ebitda is not None and ebitda > 0:
                ev = mkt_cap + (debt or Decimal("0")) - cash
                ev_ebitda = ev / ebitda

    # Multi-factor score (0-100) using available pillars so banks & non-banks are handled fairly.
    pillar_scores: list[float] = []
    if roe is not None:
        pillar_scores.append(min(100.0, max(0.0, float(roe) * 400.0)))
    if net_margin is not None:
        pillar_scores.append(min(100.0, max(0.0, float(net_margin) * 400.0)))
    if op_margin is not None:
        pillar_scores.append(min(100.0, max(0.0, float(op_margin) * 350.0)))
    if fcf_margin is not None:
        pillar_scores.append(min(100.0, max(0.0, 50.0 + float(fcf_margin) * 250.0)))
    if rev_growth is not None:
        pillar_scores.append(min(100.0, max(0.0, 50.0 + float(rev_growth) * 200.0)))
    if debt_to_equity is not None:
        pillar_scores.append(min(100.0, max(0.0, 100.0 - float(debt_to_equity) * 40.0)))
    if interest_cov is not None:
        pillar_scores.append(min(100.0, max(0.0, float(interest_cov) * 10.0)))
    if pe_ratio is not None:
        pillar_scores.append(min(100.0, max(0.0, 110.0 - float(pe_ratio) * 2.0)))
    if pb_ratio is not None:
        pillar_scores.append(min(100.0, max(0.0, 100.0 - float(pb_ratio) * 10.0)))

    fundamental_score = (
        Decimal(str(round(sum(pillar_scores) / len(pillar_scores), 2)))
        if pillar_scores
        else Decimal("50.00")
    )

    return {
        "revenue_growth_yoy": rev_growth,
        "net_income_growth_yoy": ni_growth,
        "operating_margin": op_margin,
        "net_margin": net_margin,
        "roe": roe,
        "roce": roce,
        "debt_to_equity": debt_to_equity,
        "interest_coverage": interest_cov,
        "current_ratio": current_ratio,
        "fcf_margin": fcf_margin,
        "pe_ratio": pe_ratio,
        "pb_ratio": pb_ratio,
        "ev_ebitda": ev_ebitda,
        "fundamental_score": fundamental_score,
    }


def build_ttm_statement(
    quarterly_rows: list[dict[str, Any]],
    ref_date: date,
) -> dict[str, Any] | None:
    """Aggregate the 4 most recent point-in-time quarters into a TTM statement."""
    visible_q = sorted(
        [r for r in quarterly_rows if r["published_at"] <= ref_date],
        key=lambda r: r["period_end_date"],
        reverse=True,
    )
    if len(visible_q) < 4:
        return None
    last4 = visible_q[:4]
    latest_q = last4[0]

    flow_fields = (
        "revenue",
        "ebitda",
        "operating_income",
        "net_income",
        "interest_expense",
        "operating_cash_flow",
        "capex",
        "free_cash_flow",
        "diluted_eps",
    )
    ttm = dict(latest_q)
    for field in flow_fields:
        vals = [q.get(field) for q in last4]
        ttm[field] = sum(vals, Decimal("0")) if all(v is not None for v in vals) else None
    return ttm


def ingest_sample_fundamentals(
    symbols: tuple[str, ...] = SAMPLE_EQUITIES,
    as_of_date: date | None = None,
    delay_seconds: float = 0.4,
    config: DatabaseConfig | None = None,
) -> dict[str, int]:
    """Ingest annual + quarterly statements via yfinance and compute point-in-time ratios."""
    init_all_schemas(config=config)
    ref_date = as_of_date or date.today()
    source_id = upsert_data_source(
        name="yfinance_fundamentals",
        source_type="unofficial_api",
        base_url="https://finance.yahoo.com/",
        notes="Prototype fundamentals with conservative 45d/60d SEBI filing lag",
        config=config,
    )

    stmt_sql = """
        INSERT INTO financial_statements (
            security_id, period_end_date, published_at, period_type,
            revenue, ebitda, operating_income, net_income, interest_expense,
            total_assets, total_equity, total_debt, cash_and_equivalents,
            current_assets, current_liabilities, operating_cash_flow,
            capex, free_cash_flow, diluted_eps, shares_outstanding,
            raw_payload, source_id
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s
        )
        ON CONFLICT (security_id, period_end_date, period_type) DO UPDATE
        SET published_at = EXCLUDED.published_at,
            revenue = EXCLUDED.revenue,
            ebitda = EXCLUDED.ebitda,
            operating_income = EXCLUDED.operating_income,
            net_income = EXCLUDED.net_income,
            total_assets = EXCLUDED.total_assets,
            total_equity = EXCLUDED.total_equity,
            total_debt = EXCLUDED.total_debt,
            free_cash_flow = EXCLUDED.free_cash_flow,
            diluted_eps = EXCLUDED.diluted_eps,
            shares_outstanding = EXCLUDED.shares_outstanding,
            raw_payload = EXCLUDED.raw_payload,
            source_id = EXCLUDED.source_id;
    """

    statements_saved = 0
    ratios_saved = 0

    for idx, symbol in enumerate(symbols):
        if idx > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)

        ticker = yf.Ticker(f"{symbol}.NS")
        try:
            info = ticker.info or {}
        except Exception:
            info = {}
        sector = info.get("sector") or FALLBACK_SECTORS.get(symbol)
        reporting_currency = str(info.get("financialCurrency") or "INR").upper()

        with get_connection(config) as conn:
            with conn.transaction():
                row = conn.execute(
                    "SELECT id FROM securities WHERE exchange = 'NSE' AND symbol = %s;",
                    (symbol,),
                ).fetchone()
                if row is None:
                    continue
                sec_id = int(row[0])
                if sector:
                    conn.execute(
                        "UPDATE securities SET sector = %s, updated_at = NOW() WHERE id = %s;",
                        (str(sector), sec_id),
                    )

        annual_rows = _extract_statement_rows(
            ticker.financials, ticker.balance_sheet, ticker.cashflow, "ANNUAL"
        )
        quarterly_rows = _extract_statement_rows(
            ticker.quarterly_financials,
            ticker.quarterly_balance_sheet,
            ticker.quarterly_cashflow,
            "QUARTERLY",
        )
        all_rows = annual_rows + quarterly_rows

        if all_rows:
            params = [
                (
                    sec_id,
                    r["period_end_date"],
                    r["published_at"],
                    r["period_type"],
                    r["revenue"],
                    r["ebitda"],
                    r["operating_income"],
                    r["net_income"],
                    r["interest_expense"],
                    r["total_assets"],
                    r["total_equity"],
                    r["total_debt"],
                    r["cash_and_equivalents"],
                    r["current_assets"],
                    r["current_liabilities"],
                    r["operating_cash_flow"],
                    r["capex"],
                    r["free_cash_flow"],
                    r["diluted_eps"],
                    r["shares_outstanding"],
                    r["raw_payload"],
                    source_id,
                )
                for r in all_rows
            ]
            with get_connection(config) as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.executemany(stmt_sql, params)
            statements_saved += len(params)

        # Point-in-time ratio computation: prefer TTM (4 quarters) when available, else latest ANNUAL.
        visible_annual = sorted(
            [r for r in annual_rows if r["published_at"] <= ref_date],
            key=lambda r: r["period_end_date"],
            reverse=True,
        )
        ttm_stmt = build_ttm_statement(quarterly_rows, ref_date)
        if ttm_stmt is not None:
            latest_stmt = ttm_stmt
            prior_stmt = visible_annual[0] if visible_annual and visible_annual[0]["period_end_date"] < ttm_stmt["period_end_date"] else (visible_annual[1] if len(visible_annual) > 1 else None)
        elif visible_annual:
            latest_stmt = visible_annual[0]
            prior_stmt = visible_annual[1] if len(visible_annual) > 1 else None
        else:
            continue

        with get_connection(config) as conn:
            px_row = conn.execute(
                """
                SELECT close_price
                FROM daily_prices
                WHERE security_id = %s AND trade_date <= %s
                ORDER BY trade_date DESC
                LIMIT 1;
                """,
                (sec_id, ref_date),
            ).fetchone()
        latest_price = Decimal(str(px_row[0])) if px_row is not None else None

        ratios = compute_ratios_from_statements(
            latest_stmt,
            prior_stmt,
            latest_price,
            reporting_currency=reporting_currency,
        )

        ratio_sql = """
            INSERT INTO fundamental_ratios (
                security_id, as_of_date, period_end_date, published_at,
                revenue_growth_yoy, net_income_growth_yoy, operating_margin,
                net_margin, roe, roce, debt_to_equity, interest_coverage,
                current_ratio, fcf_margin, pe_ratio, pb_ratio, ev_ebitda,
                fundamental_score
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (security_id, as_of_date) DO UPDATE
            SET period_end_date = EXCLUDED.period_end_date,
                published_at = EXCLUDED.published_at,
                revenue_growth_yoy = EXCLUDED.revenue_growth_yoy,
                net_income_growth_yoy = EXCLUDED.net_income_growth_yoy,
                operating_margin = EXCLUDED.operating_margin,
                net_margin = EXCLUDED.net_margin,
                roe = EXCLUDED.roe,
                roce = EXCLUDED.roce,
                debt_to_equity = EXCLUDED.debt_to_equity,
                interest_coverage = EXCLUDED.interest_coverage,
                current_ratio = EXCLUDED.current_ratio,
                fcf_margin = EXCLUDED.fcf_margin,
                pe_ratio = EXCLUDED.pe_ratio,
                pb_ratio = EXCLUDED.pb_ratio,
                ev_ebitda = EXCLUDED.ev_ebitda,
                fundamental_score = EXCLUDED.fundamental_score;
        """
        with get_connection(config) as conn:
            with conn.transaction():
                conn.execute(
                    ratio_sql,
                    (
                        sec_id,
                        ref_date,
                        latest_stmt["period_end_date"],
                        latest_stmt["published_at"],
                        ratios["revenue_growth_yoy"],
                        ratios["net_income_growth_yoy"],
                        ratios["operating_margin"],
                        ratios["net_margin"],
                        ratios["roe"],
                        ratios["roce"],
                        ratios["debt_to_equity"],
                        ratios["interest_coverage"],
                        ratios["current_ratio"],
                        ratios["fcf_margin"],
                        ratios["pe_ratio"],
                        ratios["pb_ratio"],
                        ratios["ev_ebitda"],
                        ratios["fundamental_score"],
                    ),
                )
        ratios_saved += 1

    # Update sector percentile rank for ref_date.
    with get_connection(config) as conn:
        with conn.transaction():
            conn.execute(
                """
                WITH ranked AS (
                    SELECT fr.id,
                           PERCENT_RANK() OVER (
                               PARTITION BY COALESCE(s.sector, 'Unknown')
                               ORDER BY fr.fundamental_score ASC
                           ) AS pct
                    FROM fundamental_ratios fr
                    JOIN securities s ON s.id = fr.security_id
                    WHERE fr.as_of_date = %s
                )
                UPDATE fundamental_ratios fr
                SET sector_rank_pct = ROUND(ranked.pct::numeric, 4)
                FROM ranked
                WHERE fr.id = ranked.id;
                """,
                (ref_date,),
            )

    return {"statements_saved": statements_saved, "ratios_saved": ratios_saved}
