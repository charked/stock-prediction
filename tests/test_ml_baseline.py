"""Unit and integration tests for chronological splitting and linear baseline ML."""

import numpy as np
import pandas as pd

from stock_intel.features import build_feature_dataset
from stock_intel.ml_baseline import (
    FEATURE_COLUMNS,
    chronological_split,
    evaluate_predictions,
    train_linear_baseline,
)
from stock_intel.sample_backfill import SAMPLE_EQUITIES


def test_chronological_split_enforces_purge_gap() -> None:
    dates = pd.bdate_range("2024-01-01", periods=200)
    df = pd.DataFrame({"trade_date": dates, "val": np.arange(200)})
    train_df, test_df, info = chronological_split(df, train_frac=0.5, purge_days=20)

    assert info.train_end < info.test_start
    assert train_df["trade_date"].max() <= info.train_end
    assert test_df["trade_date"].min() >= info.test_start
    # Ensure at least 20 trading-day rows were purged between train and test.
    assert len(train_df) + len(test_df) <= len(df) - 20


def test_evaluate_predictions_metrics() -> None:
    y_true = np.array([0.10, -0.05, 0.08, -0.02])
    y_pred = np.array([0.09, -0.04, 0.05, -0.01])
    y_prob = np.array([0.8, 0.2, 0.7, 0.3])

    metrics = evaluate_predictions(y_true, y_pred, y_prob)
    assert metrics["directional_accuracy"] == 1.0
    assert metrics["mae"] > 0.0
    assert metrics["rmse"] >= metrics["mae"]
    assert metrics["brier_score"] < 0.1


def test_train_linear_baseline_on_sample_stocks() -> None:
    df = build_feature_dataset(SAMPLE_EQUITIES)
    result = train_linear_baseline(df, target_col="target_ret_63d", horizon_days=63)

    split = result["split_info"]
    assert split.train_end < split.test_start
    assert split.train_rows > 500
    assert split.test_rows > 200

    metrics = result["metrics"]
    assert 0.0 <= metrics["directional_accuracy"] <= 1.0
    assert 0.0 <= metrics["brier_score"] <= 1.0
    assert len(FEATURE_COLUMNS) == 17
