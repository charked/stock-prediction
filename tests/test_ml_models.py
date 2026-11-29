"""Integration tests for XGBoost, LightGBM, and model comparison."""

from stock_intel.features import build_feature_dataset
from stock_intel.ml_baseline import FEATURE_COLUMNS
from stock_intel.ml_models import (
    compare_baseline_models,
    train_lightgbm_model,
    train_xgboost_model,
)
from stock_intel.sample_backfill import SAMPLE_EQUITIES


def test_xgboost_and_lightgbm_comparison() -> None:
    df = build_feature_dataset(SAMPLE_EQUITIES)

    xgb_res = train_xgboost_model(df, target_col="target_ret_63d", horizon_days=63)
    lgb_res = train_lightgbm_model(df, target_col="target_ret_63d", horizon_days=63)

    assert set(xgb_res["feature_importance"].keys()) == set(FEATURE_COLUMNS)
    assert set(lgb_res["feature_importance"].keys()) == set(FEATURE_COLUMNS)
    assert xgb_res["split_info"] == lgb_res["split_info"]

    comparison = compare_baseline_models(df, target_col="target_ret_63d", horizon_days=63)
    assert list(comparison["model"]) == ["linear_baseline", "xgboost", "lightgbm"]
    assert (comparison["brier_score"] >= 0.0).all()
    assert (comparison["brier_score"] <= 1.0).all()
