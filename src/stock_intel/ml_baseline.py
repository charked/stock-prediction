"""Chronological splitting, evaluation metrics, and linear baseline models."""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import brier_score_loss, mean_absolute_error, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

FEATURE_COLUMNS: tuple[str, ...] = (
    "ret_5d",
    "ret_21d",
    "ret_63d",
    "ret_126d",
    "ret_252d",
    "sma_20_ratio",
    "sma_50_ratio",
    "sma_200_ratio",
    "rsi_14",
    "macd",
    "macd_signal",
    "macd_hist",
    "vol_21d",
    "vol_63d",
    "vol_ratio_20d",
    "rel_ret_63d",
    "rel_ret_252d",
)


@dataclass(frozen=True)
class SplitInfo:
    """Metadata describing a purged chronological train/test split."""

    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    purge_days: int
    train_rows: int
    test_rows: int


def chronological_split(
    df: pd.DataFrame,
    date_col: str = "trade_date",
    train_frac: float = 0.65,
    purge_days: int = 63,
) -> tuple[pd.DataFrame, pd.DataFrame, SplitInfo]:
    """Split a panel DataFrame chronologically with a purge gap between train and test."""
    if df.empty:
        raise ValueError("Cannot split an empty DataFrame.")

    unique_dates = pd.Index(sorted(pd.to_datetime(df[date_col]).unique()))
    train_end_idx = max(0, int(len(unique_dates) * train_frac) - 1)
    test_start_idx = train_end_idx + 1 + purge_days

    if test_start_idx >= len(unique_dates):
        raise ValueError(
            f"Not enough unique dates ({len(unique_dates)}) for train_frac={train_frac} "
            f"and purge_days={purge_days}."
        )

    train_end = unique_dates[train_end_idx]
    test_start = unique_dates[test_start_idx]

    dates_series = pd.to_datetime(df[date_col])
    train_df = df.loc[dates_series <= train_end].copy()
    test_df = df.loc[dates_series >= test_start].copy()

    info = SplitInfo(
        train_start=unique_dates[0],
        train_end=train_end,
        test_start=test_start,
        test_end=unique_dates[-1],
        purge_days=purge_days,
        train_rows=len(train_df),
        test_rows=len(test_df),
    )
    return train_df, test_df, info


def evaluate_predictions(
    y_true: np.ndarray,
    y_pred_return: np.ndarray,
    y_pred_prob: np.ndarray,
) -> dict[str, float]:
    """Compute regression, ranking, directional, and calibration metrics."""
    y_true_arr = np.asarray(y_true, dtype=float)
    y_pred_arr = np.asarray(y_pred_return, dtype=float)
    y_prob_arr = np.asarray(y_pred_prob, dtype=float)

    y_pos = (y_true_arr > 0.0).astype(int)
    dir_acc = float(np.mean((y_pred_arr > 0.0) == (y_true_arr > 0.0)))

    corr = spearmanr(y_pred_arr, y_true_arr).statistic
    rank_ic = 0.0 if np.isnan(corr) else float(corr)

    return {
        "mae": float(mean_absolute_error(y_true_arr, y_pred_arr)),
        "rmse": float(root_mean_squared_error(y_true_arr, y_pred_arr)),
        "directional_accuracy": dir_acc,
        "rank_ic": rank_ic,
        "brier_score": float(brier_score_loss(y_pos, np.clip(y_prob_arr, 0.0, 1.0))),
    }


def train_linear_baseline(
    df: pd.DataFrame,
    target_col: str = "target_ret_63d",
    horizon_days: int = 63,
    train_frac: float = 0.65,
) -> dict[str, Any]:
    """Train Ridge + LogisticRegression baseline on a purged chronological split."""
    clean = df.dropna(subset=[*FEATURE_COLUMNS, target_col]).copy()
    train_df, test_df, split_info = chronological_split(
        clean, train_frac=train_frac, purge_days=horizon_days
    )

    x_train = train_df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
    y_train = train_df[target_col].to_numpy(dtype=float)
    x_test = test_df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
    y_test = test_df[target_col].to_numpy(dtype=float)

    reg_model = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("ridge", Ridge(alpha=10.0)),
        ]
    )
    reg_model.fit(x_train, y_train)
    pred_return = reg_model.predict(x_test)

    y_train_pos = (y_train > 0.0).astype(int)
    clf_model = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("logreg", LogisticRegression(C=0.1, max_iter=1000)),
        ]
    )
    clf_model.fit(x_train, y_train_pos)
    pred_prob = clf_model.predict_proba(x_test)[:, 1]

    metrics = evaluate_predictions(y_test, pred_return, pred_prob)
    return {
        "model_name": "linear_baseline",
        "target_col": target_col,
        "split_info": split_info,
        "metrics": metrics,
        "reg_model": reg_model,
        "clf_model": clf_model,
    }
