-- Phase 4: Historical daily OHLCV prices, corporate actions, and ingestion logs.

CREATE TABLE IF NOT EXISTS daily_prices (
    id BIGSERIAL PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    trade_date DATE NOT NULL,
    open_price NUMERIC(14, 4) NOT NULL,
    high_price NUMERIC(14, 4) NOT NULL,
    low_price NUMERIC(14, 4) NOT NULL,
    close_price NUMERIC(14, 4) NOT NULL,
    prev_close NUMERIC(14, 4),
    adj_close NUMERIC(14, 4),
    volume BIGINT NOT NULL DEFAULT 0,
    turnover_value NUMERIC(20, 2),
    trades_count INTEGER,
    source_id INTEGER REFERENCES data_sources(id),
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_daily_prices_security_date UNIQUE (security_id, trade_date),
    CONSTRAINT chk_daily_prices_positive CHECK (
        open_price > 0 AND high_price > 0 AND low_price > 0 AND close_price > 0 AND volume >= 0
    )
);

CREATE INDEX IF NOT EXISTS idx_daily_prices_trade_date
    ON daily_prices (trade_date);

CREATE TABLE IF NOT EXISTS corporate_actions (
    id SERIAL PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    ex_date DATE NOT NULL,
    action_type TEXT NOT NULL,
    ratio_numerator NUMERIC(12, 4),
    ratio_denominator NUMERIC(12, 4),
    cash_amount NUMERIC(12, 4),
    notes TEXT,
    source_id INTEGER REFERENCES data_sources(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_corporate_actions UNIQUE (security_id, ex_date, action_type)
);

CREATE INDEX IF NOT EXISTS idx_corporate_actions_ex_date
    ON corporate_actions (ex_date);

CREATE TABLE IF NOT EXISTS ingestion_logs (
    id BIGSERIAL PRIMARY KEY,
    source_id INTEGER REFERENCES data_sources(id),
    run_name TEXT NOT NULL,
    target_date DATE,
    status TEXT NOT NULL,
    rows_processed INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);
