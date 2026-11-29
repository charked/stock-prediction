-- Phase 2: Initial relational schema for data provenance and securities master.

CREATE TABLE IF NOT EXISTS data_sources (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    source_type TEXT NOT NULL,
    base_url TEXT,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS securities (
    id SERIAL PRIMARY KEY,
    symbol TEXT NOT NULL,
    isin TEXT UNIQUE,
    company_name TEXT NOT NULL,
    exchange TEXT NOT NULL DEFAULT 'NSE',
    instrument_type TEXT NOT NULL DEFAULT 'EQUITY',
    sector TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    source_id INTEGER REFERENCES data_sources(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_securities_exchange_symbol UNIQUE (exchange, symbol)
);

CREATE INDEX IF NOT EXISTS idx_securities_instrument_type
    ON securities (instrument_type);

CREATE INDEX IF NOT EXISTS idx_securities_sector
    ON securities (sector);
