"""Controlled model improvement: walk-forward validation, registry, and weekly reports."""

import json
from pathlib import Path
from typing import Any

import joblib
from lightgbm import LGBMClassifier, LGBMRegressor
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.model_selection import TimeSeriesSplit
from xgboost import XGBClassifier, XGBRegressor

from stock_intel.config import DatabaseConfig, PROJECT_ROOT
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.ml_baseline import FEATURE_COLUMNS, evaluate_predictions

MODELS_DIR = PROJECT_ROOT / "data" / "models"


def walk_forward_validate(
    df: pd.DataFrame,
    model_type: str = "xgboost",
    target_col: str = "target_ret_63d",
    horizon_days: int = 63,
    n_folds: int = 3,
) -> dict[str, Any]:
    """Run expanding-window chronological walk-forward validation with purge gaps."""
    clean = df.dropna(subset=[*FEATURE_COLUMNS, target_col]).copy()
    clean["trade_date"] = pd.to_datetime(clean["trade_date"])
    unique_dates = pd.Index(sorted(clean["trade_date"].unique()))

    min_train_dates = max(120, len(unique_dates) // 2)
    remaining = len(unique_dates) - min_train_dates - horizon_days
    if remaining < n_folds * 15:
        raise ValueError("Not enough dates for walk-forward validation with purge gap.")

    fold_size = remaining // n_folds
    fold_metrics: list[dict[str, float]] = []

    for fold in range(n_folds):
        train_end_idx = min_train_dates + fold * fold_size - 1
        test_start_idx = train_end_idx + 1 + horizon_days
        test_end_idx = (
            min(len(unique_dates) - 1, test_start_idx + fold_size - 1)
            if fold < n_folds - 1
            else len(unique_dates) - 1
        )

        train_end = unique_dates[train_end_idx]
        test_start = unique_dates[test_start_idx]
        test_end = unique_dates[test_end_idx]

        train_df = clean.loc[clean["trade_date"] <= train_end]
        test_df = clean.loc[
            (clean["trade_date"] >= test_start) & (clean["trade_date"] <= test_end)
        ]

        x_train = train_df[list(FEATURE_COLUMNS)]
        y_train = train_df[target_col].to_numpy(dtype=float)
        x_test = test_df[list(FEATURE_COLUMNS)]
        y_test = test_df[target_col].to_numpy(dtype=float)

        if model_type == "xgboost":
            reg = XGBRegressor(
                n_estimators=100, max_depth=3, learning_rate=0.05,
                subsample=0.8, colsample_bytree=0.8, reg_lambda=5.0,
                random_state=42, n_jobs=4,
            )
            base_clf = XGBClassifier(
                n_estimators=100, max_depth=3, learning_rate=0.05,
                subsample=0.8, colsample_bytree=0.8, reg_lambda=5.0,
                random_state=42, n_jobs=4, eval_metric="logloss",
            )
        elif model_type == "lightgbm":
            reg = LGBMRegressor(
                n_estimators=100, max_depth=3, num_leaves=7, learning_rate=0.05,
                subsample=0.8, colsample_bytree=0.8, reg_lambda=5.0,
                random_state=42, n_jobs=4, verbose=-1,
            )
            base_clf = LGBMClassifier(
                n_estimators=100, max_depth=3, num_leaves=7, learning_rate=0.05,
                subsample=0.8, colsample_bytree=0.8, reg_lambda=5.0,
                random_state=42, n_jobs=4, verbose=-1,
            )
        else:
            raise ValueError(f"Unsupported model_type: {model_type}")

        clf = CalibratedClassifierCV(
            estimator=base_clf,
            method="sigmoid",
            cv=TimeSeriesSplit(n_splits=3),
        )
        reg.fit(x_train, y_train)
        clf.fit(x_train, (y_train > 0.0).astype(int))
        metrics = evaluate_predictions(
            y_test, reg.predict(x_test), clf.predict_proba(x_test)[:, 1]
        )
        fold_metrics.append(metrics)

    avg_metrics = {
        k: round(float(np.mean([m[k] for m in fold_metrics])), 6)
        for k in fold_metrics[0]
    }
    return {
        "model_type": model_type,
        "horizon_days": horizon_days,
        "folds_count": n_folds,
        "dataset_rows": len(clean),
        "train_start": unique_dates[0].date(),
        "test_end": unique_dates[-1].date(),
        "metrics": avg_metrics,
    }


def should_promote(
    candidate_metrics: dict[str, float],
    champion_metrics: dict[str, float] | None,
) -> tuple[bool, str]:
    """Decide whether a candidate model meets strict promotion criteria."""
    if champion_metrics is None:
        if (
            candidate_metrics["directional_accuracy"] > 0.50
            and candidate_metrics["rank_ic"] > 0.0
            and candidate_metrics["brier_score"] < 0.25
        ):
            return True, "No existing champion; candidate passed baseline quality gates."
        return (
            False,
            "Rejected: initial champion requires directional_accuracy > 0.50, "
            "rank_ic > 0, and brier_score < 0.25.",
        )

    better_ic = candidate_metrics["rank_ic"] > champion_metrics["rank_ic"]
    better_or_equal_brier = candidate_metrics["brier_score"] <= champion_metrics["brier_score"]
    if better_ic and better_or_equal_brier:
        return True, "Promoted: improved Rank IC without degrading Brier calibration."
    return False, "Rejected: did not outperform current champion on Rank IC and Brier score."


def save_promoted_artifact(
    model_name: str,
    version: str,
    reg_model: Any,
    clf_model: Any,
) -> Path:
    """Persist promoted regressor + calibrated classifier bundle to disk."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    artifact_path = MODELS_DIR / f"{model_name}_{version}.joblib"
    joblib.dump(
        {
            "reg_model": reg_model,
            "clf_model": clf_model,
            "features": list(FEATURE_COLUMNS),
        },
        artifact_path,
    )
    return artifact_path


def load_promoted_model(
    horizon_days: int = 63,
    config: DatabaseConfig | None = None,
) -> dict[str, Any] | None:
    """Load the active PROMOTED model artifact for horizon_days, if any exists."""
    with get_connection(config) as conn:
        row = conn.execute(
            """
            SELECT model_name, version, params
            FROM model_registry
            WHERE horizon_days = %s AND status = 'PROMOTED'
            ORDER BY promoted_at DESC NULLS LAST
            LIMIT 1;
            """,
            (horizon_days,),
        ).fetchone()
    if row is None:
        return None
    params = row[2] or {}
    artifact_str = params.get("artifact_path")
    if not artifact_str:
        return None
    artifact_path = Path(artifact_str)
    if not artifact_path.exists():
        return None
    bundle = joblib.load(artifact_path)
    bundle["model_name"] = row[0]
    bundle["version"] = row[1]
    return bundle


def register_and_maybe_promote(
    validation_result: dict[str, Any],
    version: str,
    params: dict[str, Any] | None = None,
    config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Register candidate model in model_registry and promote only if validated."""
    init_all_schemas(config=config)
    model_name = str(validation_result["model_type"])
    horizon_days = int(validation_result["horizon_days"])
    cand_metrics = validation_result["metrics"]

    with get_connection(config) as conn:
        with conn.transaction():
            champ_row = conn.execute(
                """
                SELECT id, metrics
                FROM model_registry
                WHERE horizon_days = %s AND status = 'PROMOTED'
                ORDER BY promoted_at DESC NULLS LAST
                LIMIT 1;
                """,
                (horizon_days,),
            ).fetchone()
            champion_id = int(champ_row[0]) if champ_row else None
            champion_metrics = champ_row[1] if champ_row else None

            promote, reason = should_promote(cand_metrics, champion_metrics)
            status = "PROMOTED" if promote else "CANDIDATE"

            if promote and champion_id is not None:
                conn.execute(
                    "UPDATE model_registry SET status = 'ARCHIVED' WHERE id = %s;",
                    (champion_id,),
                )

            reg_row = conn.execute(
                """
                INSERT INTO model_registry (
                    model_name, version, horizon_days, features, params, metrics,
                    status, promoted_at
                )
                VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, CASE WHEN %s THEN NOW() ELSE NULL END)
                ON CONFLICT (model_name, version) DO UPDATE
                SET metrics = EXCLUDED.metrics,
                    status = EXCLUDED.status,
                    promoted_at = EXCLUDED.promoted_at
                RETURNING id;
                """,
                (
                    model_name,
                    version,
                    horizon_days,
                    json.dumps(list(FEATURE_COLUMNS)),
                    json.dumps(params or {}),
                    json.dumps(cand_metrics),
                    status,
                    promote,
                ),
            ).fetchone()
            assert reg_row is not None
            registry_id = int(reg_row[0])

            conn.execute(
                """
                INSERT INTO training_runs (
                    model_registry_id, dataset_rows, train_start, test_end,
                    folds_count, promoted, decision_reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s);
                """,
                (
                    registry_id,
                    int(validation_result["dataset_rows"]),
                    validation_result["train_start"],
                    validation_result["test_end"],
                    int(validation_result["folds_count"]),
                    promote,
                    reason,
                ),
            )

    return {
        "registry_id": registry_id,
        "status": status,
        "promoted": promote,
        "reason": reason,
        "metrics": cand_metrics,
    }


def generate_weekly_performance_report(
    config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Summarize matured prediction outcomes for weekly review."""
    with get_connection(config) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*),
                   AVG(CASE WHEN directional_hit THEN 1.0 ELSE 0.0 END)::float8,
                   AVG(actual_return)::float8,
                   AVG(excess_return)::float8
            FROM prediction_outcomes;
            """
        ).fetchone()
    assert row is not None
    return {
        "evaluated_count": int(row[0]),
        "hit_rate": round(float(row[1]), 4) if row[1] is not None else None,
        "avg_actual_return": round(float(row[2]), 4) if row[2] is not None else None,
        "avg_excess_return": round(float(row[3]), 4) if row[3] is not None else None,
    }
