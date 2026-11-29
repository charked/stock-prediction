-- Phase 3: NSE universe metadata and symbol change history.

ALTER TABLE securities
    ADD COLUMN IF NOT EXISTS series TEXT,
    ADD COLUMN IF NOT EXISTS listing_date DATE,
    ADD COLUMN IF NOT EXISTS face_value NUMERIC(10, 2),
    ADD COLUMN IF NOT EXISTS paid_up_value NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS market_lot INTEGER,
    ADD COLUMN IF NOT EXISTS is_eligible BOOLEAN NOT NULL DEFAULT TRUE;

CREATE INDEX IF NOT EXISTS idx_securities_series
    ON securities (series);

CREATE INDEX IF NOT EXISTS idx_securities_eligible
    ON securities (is_eligible);

CREATE TABLE IF NOT EXISTS security_symbol_history (
    id SERIAL PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    old_symbol TEXT NOT NULL,
    new_symbol TEXT NOT NULL,
    effective_date DATE,
    source_id INTEGER REFERENCES data_sources(id),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_symbol_history UNIQUE (security_id, old_symbol, new_symbol)
);
