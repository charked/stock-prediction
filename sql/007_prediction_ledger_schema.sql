-- Phase 11: Immutable prediction ledger, user decisions, and outcome evaluation.

CREATE TABLE IF NOT EXISTS recommendations (
    id BIGSERIAL PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    prediction_date DATE NOT NULL,
    reference_price NUMERIC(14, 4) NOT NULL,
    horizon_days INTEGER NOT NULL,
    expected_return NUMERIC(10, 6) NOT NULL,
    prob_positive NUMERIC(6, 4) NOT NULL,
    prob_outperform NUMERIC(6, 4),
    category TEXT NOT NULL,
    composite_score NUMERIC(8, 2) NOT NULL,
    model_version TEXT NOT NULL,
    data_as_of DATE NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_recommendations_sec_date
    ON recommendations (security_id, prediction_date DESC);

CREATE TABLE IF NOT EXISTS user_decisions (
    id BIGSERIAL PRIMARY KEY,
    recommendation_id BIGINT NOT NULL REFERENCES recommendations(id) ON DELETE RESTRICT,
    decision TEXT NOT NULL,
    notes TEXT,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_user_decision CHECK (
        decision IN (
            'ACCEPTED', 'IGNORED', 'REJECTED', 'WATCHLIST',
            'ALREADY_OWNED', 'PURCHASED_MANUAL', 'SOLD_MANUAL'
        )
    )
);

CREATE TABLE IF NOT EXISTS prediction_outcomes (
    id BIGSERIAL PRIMARY KEY,
    recommendation_id BIGINT NOT NULL UNIQUE REFERENCES recommendations(id) ON DELETE RESTRICT,
    maturity_date DATE NOT NULL,
    exit_price NUMERIC(14, 4) NOT NULL,
    actual_return NUMERIC(10, 6) NOT NULL,
    benchmark_return NUMERIC(10, 6),
    excess_return NUMERIC(10, 6),
    directional_hit BOOLEAN NOT NULL,
    evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
