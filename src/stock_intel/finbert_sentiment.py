"""FinBERT financial sentiment scoring and evaluation on Indian news."""

from functools import lru_cache
from typing import Any, Sequence

from transformers import pipeline

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection

FINBERT_MODEL_ID = "ProsusAI/finbert"


@lru_cache(maxsize=1)
def _get_finbert_pipeline() -> Any:
    """Lazy-load ProsusAI/finbert on CPU."""
    return pipeline(
        "sentiment-analysis",
        model=FINBERT_MODEL_ID,
        tokenizer=FINBERT_MODEL_ID,
        device=-1,
        truncation=True,
        max_length=512,
    )


def score_texts_with_finbert(texts: Sequence[str]) -> list[tuple[str, float]]:
    """Score financial texts using FinBERT, returning [(label, confidence_score)]."""
    if not texts:
        return []
    nlp = _get_finbert_pipeline()
    outputs = nlp(list(texts))
    results: list[tuple[str, float]] = []
    for out in outputs:
        label = str(out["label"]).strip().lower()
        score = round(float(out["score"]), 4)
        results.append((label, score))
    return results


def upgrade_events_with_finbert(
    limit: int = 200,
    config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Score rule_baseline_v1 events with FinBERT, measure agreement, and update DB."""
    with get_connection(config) as conn:
        rows = conn.execute(
            """
            SELECT me.id, ni.headline, COALESCE(ni.summary, ''), me.sentiment_label
            FROM market_events me
            JOIN news_items ni ON ni.id = me.news_item_id
            WHERE me.model_version = 'rule_baseline_v1'
            ORDER BY ni.published_at DESC NULLS LAST, me.id DESC
            LIMIT %s;
            """,
            (limit,),
        ).fetchall()

    if not rows:
        return {"scored": 0, "agreement_rate": 0.0, "samples": []}

    texts = [f"{headline}. {summary}".strip() for _, headline, summary, _ in rows]
    predictions = score_texts_with_finbert(texts)

    agreements = 0
    samples: list[dict[str, Any]] = []
    update_params: list[tuple[Any, ...]] = []

    for (event_id, headline, _, rule_label), (fb_label, fb_score) in zip(rows, predictions):
        if fb_label == rule_label:
            agreements += 1
        if len(samples) < 5:
            samples.append(
                {
                    "headline": headline[:90],
                    "rule_label": rule_label,
                    "finbert_label": fb_label,
                    "finbert_score": fb_score,
                }
            )
        update_params.append((fb_label, fb_score, fb_label, FINBERT_MODEL_ID, event_id))

    with get_connection(config) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    UPDATE market_events
                    SET sentiment_label = %s,
                        sentiment_score = %s,
                        impact_direction = %s,
                        model_version = %s
                    WHERE id = %s;
                    """,
                    update_params,
                )

    return {
        "scored": len(rows),
        "agreement_rate": round(agreements / len(rows), 4),
        "samples": samples,
    }
