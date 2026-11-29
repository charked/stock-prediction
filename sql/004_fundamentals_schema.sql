-- Phase 7: Point-in-time financial statements and computed fundamental ratios.

CREATE TABLE IF NOT EXISTS financial_statements (
    id BIGSERIAL PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    period_end_date DATE NOT NULL,
    published_at DATE NOT NULL,
    period_type TEXT NOT NULL,
    revenue NUMERIC(20, 2),
    ebitda NUMERIC(20, 2),
    operating_income NUMERIC(20, 2),
    net_income NUMERIC(20, 2),
    interest_expense NUMERIC(20, 2),
    total_assets NUMERIC(20, 2),
    total_equity NUMERIC(20, 2),
    total_debt NUMERIC(20, 2),
    cash_and_equivalents NUMERIC(20, 2),
    current_assets NUMERIC(20, 2),
    current_liabilities NUMERIC(20, 2),
    operating_cash_flow NUMERIC(20, 2),
    capex NUMERIC(20, 2),
    free_cash_flow NUMERIC(20, 2),
    diluted_eps NUMERIC(14, 4),
    shares_outstanding NUMERIC(20, 2),
    raw_payload JSONB,
    source_id INTEGER REFERENCES data_sources(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_financial_statements UNIQUE (security_id, period_end_date, period_type),
    CONSTRAINT chk_period_type CHECK (period_type IN ('QUARTERLY', 'ANNUAL')),
    CONSTRAINT chk_published_after_period CHECK (published_at >= period_end_date)
);

CREATE INDEX IF NOT EXISTS idx_financial_statements_pit
    ON financial_statements (security_id, published_at);

CREATE TABLE IF NOT EXISTS fundamental_ratios (
    id BIGSERIAL PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    as_of_date DATE NOT NULL,
    period_end_date DATE NOT NULL,
    published_at DATE NOT NULL,
    revenue_growth_yoy NUMERIC(12, 6),
    net_income_growth_yoy NUMERIC(12, 6),
    operating_margin NUMERIC(12, 6),
    net_margin NUMERIC(12, 6),
    roe NUMERIC(12, 6),
    roce NUMERIC(12, 6),
    debt_to_equity NUMERIC(12, 6),
    interest_coverage NUMERIC(12, 6),
    current_ratio NUMERIC(12, 6),
    fcf_margin NUMERIC(12, 6),
    pe_ratio NUMERIC(12, 4),
    pb_ratio NUMERIC(12, 4),
    ev_ebitda NUMERIC(12, 4),
    fundamental_score NUMERIC(8, 4),
    sector_rank_pct NUMERIC(8, 4),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_fundamental_ratios UNIQUE (security_id, as_of_date),
    CONSTRAINT chk_ratios_pit CHECK (as_of_date >= published_at)
);

CREATE INDEX IF NOT EXISTS idx_fundamental_ratios_as_of
    ON fundamental_ratios (security_id, as_of_date);
