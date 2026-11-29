-- Phase 8: News items, extracted market events, and security mappings.

CREATE TABLE IF NOT EXISTS news_items (
    id BIGSERIAL PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES data_sources(id),
    external_id TEXT,
    url TEXT NOT NULL UNIQUE,
    headline TEXT NOT NULL,
    summary TEXT,
    published_at TIMESTAMPTZ,
    is_official_filing BOOLEAN NOT NULL DEFAULT FALSE,
    raw_payload JSONB,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_news_items_published_at
    ON news_items (published_at DESC);

CREATE TABLE IF NOT EXISTS market_events (
    id BIGSERIAL PRIMARY KEY,
    news_item_id BIGINT NOT NULL UNIQUE REFERENCES news_items(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    category TEXT,
    sentiment_label TEXT NOT NULL,
    sentiment_score NUMERIC(6, 4) NOT NULL,
    impact_direction TEXT NOT NULL,
    impact_horizon TEXT,
    materiality_score NUMERIC(6, 4),
    confidence_score NUMERIC(6, 4),
    model_version TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_sentiment_label CHECK (sentiment_label IN ('positive', 'negative', 'neutral')),
    CONSTRAINT chk_impact_direction CHECK (impact_direction IN ('positive', 'negative', 'neutral'))
);

CREATE INDEX IF NOT EXISTS idx_market_events_type
    ON market_events (event_type);

CREATE TABLE IF NOT EXISTS event_securities (
    event_id BIGINT NOT NULL REFERENCES market_events(id) ON DELETE CASCADE,
    security_id INTEGER NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    relevance_score NUMERIC(6, 4) NOT NULL DEFAULT 1.0,
    match_method TEXT NOT NULL,
    PRIMARY KEY (event_id, security_id)
);

CREATE INDEX IF NOT EXISTS idx_event_securities_security
    ON event_securities (security_id);
