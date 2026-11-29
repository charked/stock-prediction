"""Transparent, rule-based investment recommendation engine."""

from datetime import date
import math
from typing import Any

from stock_intel.config import DatabaseConfig
from stock_intel.features import compute_technical_features, load_price_series
from stock_intel.research_agent import build_company_evidence

ENGINE_VERSION = "rules_v1.0"


def classify_recommendation(
    fundamental_score: float,
    sma_200_ratio: float,
    rsi_14: float,
    vol_63d: float,
    net_news_sentiment: float,
    ml_expected_return: float,
    ml_low_confidence: bool,
) -> tuple[str, float, list[str], list[str]]:
    """Assign a transparent research category, composite score, pros, and cons."""
    reasons_for: list[str] = []
    reasons_against: list[str] = []

    if fundamental_score >= 70.0:
        reasons_for.append(f"Strong fundamental score ({fundamental_score:.1f}/100)")
    elif fundamental_score >= 55.0:
        reasons_for.append(f"Solid fundamental score ({fundamental_score:.1f}/100)")
    else:
        reasons_against.append(f"Weak fundamental score ({fundamental_score:.1f}/100)")

    tech_score = 50.0
    if sma_200_ratio > 0.0:
        tech_score += 25.0
        reasons_for.append(f"Trading {sma_200_ratio * 100:.1f}% above 200-day SMA")
    else:
        tech_score -= 20.0
        reasons_against.append(f"Trading {abs(sma_200_ratio) * 100:.1f}% below 200-day SMA")

    if 35.0 <= rsi_14 <= 68.0:
        tech_score += 15.0
        reasons_for.append(f"Healthy RSI-14 momentum ({rsi_14:.1f})")
    elif rsi_14 > 75.0:
        tech_score -= 10.0
        reasons_against.append(f"Overbought RSI-14 ({rsi_14:.1f})")
    elif rsi_14 < 30.0:
        reasons_against.append(f"Oversold / weak RSI-14 ({rsi_14:.1f})")

    if vol_63d > 0.40:
        tech_score -= 15.0
        reasons_against.append(f"Elevated 63d annualized volatility ({vol_63d * 100:.1f}%)")

    news_score = 50.0 + max(-40.0, min(40.0, net_news_sentiment * 40.0))
    if net_news_sentiment > 0.2:
        reasons_for.append("Recent news sentiment is net positive")
    elif net_news_sentiment < -0.2:
        reasons_against.append("Recent news sentiment is net negative")

    # Dampen ML contribution when model calibration is flagged as low confidence.
    ml_weight = 0.05 if ml_low_confidence else 0.15
    fund_weight = 0.50
    tech_weight = 0.30
    news_weight = 1.0 - fund_weight - tech_weight - ml_weight

    ml_score = 50.0 + max(-40.0, min(40.0, ml_expected_return * 200.0))
    if ml_low_confidence:
        reasons_against.append("Quantitative ML model flagged low_confidence (price-only baseline)")

    composite = (
        fund_weight * fundamental_score
        + tech_weight * max(0.0, min(100.0, tech_score))
        + news_weight * news_score
        + ml_weight * ml_score
    )

    if fundamental_score < 40.0 and sma_200_ratio < 0.0:
        category = "Sell review" if net_news_sentiment < -0.2 else "Avoid"
    elif composite >= 75.0 and fundamental_score >= 70.0 and sma_200_ratio > 0.0 and vol_63d <= 0.40:
        category = "Strong candidate"
    elif composite >= 65.0 and fundamental_score >= 60.0 and vol_63d <= 0.45:
        category = "Buy candidate"
    elif composite >= 52.0:
        category = "Watchlist"
    elif composite >= 42.0:
        category = "Hold / Monitor"
    else:
        category = "Avoid"

    return category, round(composite, 2), reasons_for, reasons_against


def generate_recommendation(
    symbol: str,
    horizon_days: int = 63,
    as_of_date: date | None = None,
    config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Build an explainable research recommendation combining fundamentals, tech, and news."""
    ref_date = as_of_date or date.today()
    evidence = build_company_evidence(symbol, as_of_date=ref_date, config=config)
    sec = evidence["security"]
    px = evidence.get("latest_price") or {}
    fund = evidence.get("fundamentals") or {}
    events = evidence.get("recent_events") or []

    stock_df = load_price_series(symbol.upper(), exchange="NSE", config=config)
    bench_df = load_price_series("NIFTY50", exchange="NSE_INDEX", config=config)
    feats = compute_technical_features(stock_df, benchmark_df=bench_df)
    feats = feats.loc[feats.index <= str(ref_date)].dropna(
        subset=["sma_200_ratio", "rsi_14", "vol_63d"]
    )
    if feats.empty:
        raise ValueError(f"Insufficient price history for '{symbol}' to compute features.")
    latest_feat = feats.iloc[-1]

    fundamental_score = float(fund.get("fundamental_score") or 50.0)
    sma_200_ratio = float(latest_feat["sma_200_ratio"])
    rsi_14 = float(latest_feat["rsi_14"])
    vol_63d = float(latest_feat["vol_63d"])

    sent_vals = [
        (1.0 if e["sentiment"] == "positive" else (-1.0 if e["sentiment"] == "negative" else 0.0))
        * float(e.get("sentiment_score") or 0.5)
        for e in events
    ]
    net_news_sentiment = sum(sent_vals) / len(sent_vals) if sent_vals else 0.0

    # Conservative expected return anchor based on fundamental & trend alignment.
    horizon_vol = vol_63d * math.sqrt(horizon_days / 252.0)
    base_exp_return = max(-0.20, min(0.25, ((fundamental_score - 50.0) / 500.0) + (0.2 * sma_200_ratio)))
    prob_positive = max(0.25, min(0.75, 0.50 + base_exp_return))
    prob_outperform = max(0.25, min(0.75, 0.50 + (float(latest_feat.get("rel_ret_63d") or 0.0) * 0.5)))

    category, composite, reasons_for, reasons_against = classify_recommendation(
        fundamental_score=fundamental_score,
        sma_200_ratio=sma_200_ratio,
        rsi_14=rsi_14,
        vol_63d=vol_63d,
        net_news_sentiment=net_news_sentiment,
        ml_expected_return=base_exp_return,
        ml_low_confidence=True,
    )

    return {
        "symbol": sec["symbol"],
        "company_name": sec["company_name"],
        "sector": sec.get("sector"),
        "reference_price": px.get("close_price"),
        "reference_date": px.get("trade_date"),
        "category": category,
        "composite_score": composite,
        "horizon_days": horizon_days,
        "expected_return": round(base_exp_return, 4),
        "expected_return_range": (
            round(base_exp_return - horizon_vol, 4),
            round(base_exp_return + horizon_vol, 4),
        ),
        "prob_positive": round(prob_positive, 4),
        "prob_outperform_benchmark": round(prob_outperform, 4),
        "annualized_volatility": round(vol_63d, 4),
        "downside_risk_95": round(base_exp_return - 1.65 * horizon_vol, 4),
        "confidence_level": "LOW" if len(events) == 0 else "MEDIUM",
        "fundamental_assessment": {
            "score": fundamental_score,
            "roe": fund.get("roe"),
            "net_margin": fund.get("net_margin"),
            "pe_ratio": fund.get("pe_ratio"),
        },
        "technical_assessment": {
            "sma_200_ratio": round(sma_200_ratio, 4),
            "rsi_14": round(rsi_14, 2),
            "rel_ret_63d": round(float(latest_feat.get("rel_ret_63d") or 0.0), 4),
        },
        "news_assessment": {
            "event_count": len(events),
            "net_sentiment": round(net_news_sentiment, 4),
        },
        "reasons_for": reasons_for,
        "reasons_against": reasons_against,
        "invalidation_conditions": (
            "Invalidate if fundamental_score drops below 45, price closes >10% below SMA-200, "
            "or material negative regulatory/litigation event occurs."
        ),
        "source_links": [e["url"] for e in events[:5] if e.get("url")],
        "model_version": ENGINE_VERSION,
        "data_as_of": ref_date.isoformat(),
    }
