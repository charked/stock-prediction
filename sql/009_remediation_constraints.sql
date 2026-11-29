-- Audit P1-1: Allow nullable ML forecast fields when no promoted ML model exists.

ALTER TABLE recommendations
    ALTER COLUMN expected_return DROP NOT NULL,
    ALTER COLUMN prob_positive DROP NOT NULL;
