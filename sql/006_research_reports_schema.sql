-- Phase 9: Evidence-backed AI research reports with caching and provenance.

CREATE TABLE IF NOT EXISTS research_reports (
    id BIGSERIAL PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    as_of_date DATE NOT NULL,
    report_type TEXT NOT NULL DEFAULT 'COMPANY_BRIEF',
    summary TEXT NOT NULL,
    bull_case TEXT NOT NULL,
    bear_case TEXT NOT NULL,
    risks TEXT NOT NULL,
    invalidation_conditions TEXT NOT NULL,
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_snapshot JSONB NOT NULL,
    llm_provider TEXT NOT NULL,
    llm_model TEXT NOT NULL,
    prompt_version TEXT NOT NULL DEFAULT 'v1',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_research_reports UNIQUE (security_id, as_of_date, report_type, prompt_version)
);

CREATE INDEX IF NOT EXISTS idx_research_reports_sec_date
    ON research_reports (security_id, as_of_date DESC);
