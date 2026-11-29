-- Phase 12: Model registry and controlled walk-forward training runs.

CREATE TABLE IF NOT EXISTS model_registry (
    id SERIAL PRIMARY KEY,
    model_name TEXT NOT NULL,
    version TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    features JSONB NOT NULL,
    params JSONB NOT NULL,
    metrics JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'CANDIDATE',
    trained_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    promoted_at TIMESTAMPTZ,
    CONSTRAINT uq_model_registry_name_ver UNIQUE (model_name, version),
    CONSTRAINT chk_model_status CHECK (status IN ('CANDIDATE', 'PROMOTED', 'ARCHIVED'))
);

CREATE TABLE IF NOT EXISTS training_runs (
    id BIGSERIAL PRIMARY KEY,
    model_registry_id INTEGER NOT NULL REFERENCES model_registry(id),
    dataset_rows INTEGER NOT NULL,
    train_start DATE NOT NULL,
    test_end DATE NOT NULL,
    folds_count INTEGER NOT NULL,
    promoted BOOLEAN NOT NULL DEFAULT FALSE,
    decision_reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
