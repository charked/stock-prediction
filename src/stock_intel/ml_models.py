"""XGBoost and LightGBM baseline models with identical purged splits and comparison."""

from collections.abc import Callable
from typing import Any

from lightgbm import LGBMClassifier, LGBMRegressor
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.model_selection import TimeSeriesSplit
from xgboost import XGBClassifier, XGBRegressor

from stock_intel.ml_baseline import (
    FEATURE_COLUMNS,
    chronological_split,
    evaluate_predictions,
    train_linear_baseline,
)


def _is_low_confidence(metrics: dict[str, float]) -> bool:
    """Flag low confidence if out-of-sample ranking or calibration is weak."""
    return metrics["rank_ic"] <= 0.0 or metrics["brier_score"] >= 0.25


def _train_tree_pair(
    df: pd.DataFrame,
    model_name: str,
    reg_factory: Callable[[], Any],
    clf_factory: Callable[[], Any],
    target_col: str = "target_ret_63d",
    horizon_days: int = 63,
    train_frac: float = 0.65,
) -> dict[str, Any]:
    """Train a regressor + classifier pair on a purged chronological split."""
    clean = df.dropna(subset=[*FEATURE_COLUMNS, target_col]).copy()
    train_df, test_df, split_info = chronological_split(
        clean, train_frac=train_frac, purge_days=horizon_days
    )

    x_train = train_df[list(FEATURE_COLUMNS)]
    y_train = train_df[target_col].to_numpy(dtype=float)
    x_test = test_df[list(FEATURE_COLUMNS)]
    y_test = test_df[target_col].to_numpy(dtype=float)

    reg_model = reg_factory()
    reg_model.fit(x_train, y_train)
    pred_return = reg_model.predict(x_test)

    y_train_pos = (y_train > 0.0).astype(int)
    clf_model = CalibratedClassifierCV(
        estimator=clf_factory(),
        method="sigmoid",
        cv=TimeSeriesSplit(n_splits=3),
    )
    clf_model.fit(x_train, y_train_pos)
    pred_prob = clf_model.predict_proba(x_test)[:, 1]

    metrics = evaluate_predictions(y_test, pred_return, pred_prob)
    importances = dict(
        sorted(
            zip(FEATURE_COLUMNS, map(float, reg_model.feature_importances_)),
            key=lambda item: item[1],
            reverse=True,
        )
    )

    return {
        "model_name": model_name,
        "target_col": target_col,
        "split_info": split_info,
        "metrics": metrics,
        "low_confidence": _is_low_confidence(metrics),
        "feature_importance": importances,
        "reg_model": reg_model,
        "clf_model": clf_model,
    }


def train_xgboost_model(
    df: pd.DataFrame,
    target_col: str = "target_ret_63d",
    horizon_days: int = 63,
    train_frac: float = 0.65,
) -> dict[str, Any]:
    """Train regularized CPU-based XGBoost regressor and classifier."""
    return _train_tree_pair(
        df=df,
        model_name="xgboost",
        reg_factory=lambda: XGBRegressor(
            n_estimators=100,
            max_depth=3,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_lambda=5.0,
            random_state=42,
            n_jobs=4,
        ),
        clf_factory=lambda: XGBClassifier(
            n_estimators=100,
            max_depth=3,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_lambda=5.0,
            random_state=42,
            n_jobs=4,
            eval_metric="logloss",
        ),
        target_col=target_col,
        horizon_days=horizon_days,
        train_frac=train_frac,
    )


def train_lightgbm_model(
    df: pd.DataFrame,
    target_col: str = "target_ret_63d",
    horizon_days: int = 63,
    train_frac: float = 0.65,
) -> dict[str, Any]:
    """Train regularized CPU-based LightGBM regressor and classifier."""
    return _train_tree_pair(
        df=df,
        model_name="lightgbm",
        reg_factory=lambda: LGBMRegressor(
            n_estimators=100,
            max_depth=3,
            num_leaves=7,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_lambda=5.0,
            random_state=42,
            n_jobs=4,
            verbose=-1,
        ),
        clf_factory=lambda: LGBMClassifier(
            n_estimators=100,
            max_depth=3,
            num_leaves=7,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_lambda=5.0,
            random_state=42,
            n_jobs=4,
            verbose=-1,
        ),
        target_col=target_col,
        horizon_days=horizon_days,
        train_frac=train_frac,
    )


def compare_baseline_models(
    df: pd.DataFrame,
    target_col: str = "target_ret_63d",
    horizon_days: int = 63,
    train_frac: float = 0.65,
) -> pd.DataFrame:
    """Train Linear, XGBoost, and LightGBM on identical splits and return metrics table."""
    linear_res = train_linear_baseline(
        df, target_col=target_col, horizon_days=horizon_days, train_frac=train_frac
    )
    xgb_res = train_xgboost_model(
        df, target_col=target_col, horizon_days=horizon_days, train_frac=train_frac
    )
    lgb_res = train_lightgbm_model(
        df, target_col=target_col, horizon_days=horizon_days, train_frac=train_frac
    )

    rows = []
    for res in (linear_res, xgb_res, lgb_res):
        m = res["metrics"]
        rows.append(
            {
                "model": res["model_name"],
                "mae": m["mae"],
                "rmse": m["rmse"],
                "directional_accuracy": m["directional_accuracy"],
                "rank_ic": m["rank_ic"],
                "brier_score": m["brier_score"],
                "low_confidence": res.get("low_confidence", _is_low_confidence(m)),
            }
        )
    return pd.DataFrame(rows)
