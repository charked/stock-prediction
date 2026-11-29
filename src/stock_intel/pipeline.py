"""Operational daily and weekly pipeline orchestrator."""

import argparse
from datetime import date, timedelta
import json
from typing import Any

from stock_intel.bhavcopy import ingest_udiff_bhavcopy_range
from stock_intel.config import DatabaseConfig
from stock_intel.features import build_feature_dataset
from stock_intel.finbert_sentiment import upgrade_events_with_finbert
from stock_intel.ledger import evaluate_matured_predictions
from stock_intel.model_lifecycle import (
    generate_weekly_performance_report,
    register_and_maybe_promote,
    walk_forward_validate,
)
from stock_intel.news_ingest import ingest_rss_news
from stock_intel.sample_backfill import SAMPLE_EQUITIES


def run_daily_pipeline(
    as_of_date: date | None = None,
    lookback_days: int = 3,
    finbert_limit: int = 30,
    config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Run incremental Bhavcopy, RSS news, FinBERT scoring, and outcome evaluation."""
    ref_date = as_of_date or date.today()
    start_date = ref_date - timedelta(days=lookback_days)

    bhavcopy_summary = ingest_udiff_bhavcopy_range(
        start_date=start_date,
        end_date=ref_date,
        delay_seconds=0.3,
        config=config,
    )
    news_summary = ingest_rss_news(config=config)
    finbert_summary = upgrade_events_with_finbert(limit=finbert_limit, config=config)
    ledger_summary = evaluate_matured_predictions(as_of_date=ref_date, config=config)

    return {
        "as_of_date": ref_date.isoformat(),
        "bhavcopy": bhavcopy_summary,
        "news": news_summary,
        "finbert": {"scored": finbert_summary["scored"]},
        "ledger": ledger_summary,
    }


def run_weekly_review(config: DatabaseConfig | None = None) -> dict[str, Any]:
    """Generate weekly outcome report and run walk-forward candidate check."""
    weekly_report = generate_weekly_performance_report(config=config)
    df = build_feature_dataset(SAMPLE_EQUITIES, config=config)
    wf = walk_forward_validate(df, model_type="xgboost", n_folds=3)
    promotion = register_and_maybe_promote(
        wf,
        version=f"weekly-{date.today().isoformat()}",
        config=config,
    )
    return {
        "weekly_outcome_report": weekly_report,
        "walk_forward_check": promotion,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run stock_intel daily or weekly pipeline.")
    parser.add_argument("--mode", choices=["daily", "weekly"], default="daily")
    args = parser.parse_args()

    result = run_daily_pipeline() if args.mode == "daily" else run_weekly_review()
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
