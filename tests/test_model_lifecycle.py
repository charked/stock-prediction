"""Tests for Phase 12 walk-forward validation, controlled promotion, and weekly report."""

from stock_intel.features import build_feature_dataset
from stock_intel.model_lifecycle import (
    generate_weekly_performance_report,
    register_and_maybe_promote,
    should_promote,
    walk_forward_validate,
)
from stock_intel.sample_backfill import SAMPLE_EQUITIES


def test_should_promote_gate() -> None:
    champ = {"rank_ic": 0.05, "brier_score": 0.24, "directional_accuracy": 0.55}
    better = {"rank_ic": 0.08, "brier_score": 0.22, "directional_accuracy": 0.58}
    worse = {"rank_ic": 0.02, "brier_score": 0.26, "directional_accuracy": 0.50}

    ok, _ = should_promote(better, champ)
    assert ok is True
    no, _ = should_promote(worse, champ)
    assert no is False

    # Initial champion gate must reject weak models (<=50% accuracy or high Brier).
    weak_initial = {"rank_ic": 0.01, "brier_score": 0.30, "directional_accuracy": 0.48}
    ok_init, _ = should_promote(weak_initial, None)
    assert ok_init is False


def test_walk_forward_and_registry() -> None:
    df = build_feature_dataset(SAMPLE_EQUITIES)
    wf = walk_forward_validate(df, model_type="xgboost", n_folds=3)
    assert wf["folds_count"] == 3
    assert "rank_ic" in wf["metrics"]

    res = register_and_maybe_promote(wf, version="v1.0-wf-test")
    assert res["registry_id"] > 0
    assert res["status"] in {"PROMOTED", "CANDIDATE"}

    report = generate_weekly_performance_report()
    assert report["evaluated_count"] >= 0
