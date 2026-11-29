"""Transparent, rule-based investment recommendation engine."""

from datetime import date
import math
from typing import Any

from stock_intel.config import DatabaseConfig
from stock_intel.features import compute_technical_features, load_price_series
from stock_intel.ml_baseline import FEATURE_COLUMNS
from stock_intel.model_lifecycle import load_promoted_model
from stock_intel.research_agent import build_company_evidence

ENGINE_VERSION = "rules_v1.1"


def classify_recommendation(
    fundamental_score: float | None,
    sma_200_ratio: float,
    rsi_14: float,
    vol_63d: float,
    net_news_sentiment: float,
    ml_expected_return: float | None,
    ml_low_confidence: bool,
) -> tuple[str, float, list[str], list[str]]:
    """Assign a transparent research category, composite score, pros, and cons."""
    reasons_for: list[str] = []
    reasons_against: list[str] = []

    if fundamental_score is None:
        eff_fund_score = 50.0
        reasons_against.append("Missing fundamental ratios (neutral 50/100 placeholder)")
    elif fundamental_score >= 70.0:
        eff_fund_score = fundamental_score
        reasons_for.append(f"Strong fundamental score ({fundamental_score:.1f}/100)")
    elif fundamental_score >= 55.0:
        eff_fund_score = fundamental_score
        reasons_for.append(f"Solid fundamental score ({fundamental_score:.1f}/100)")
    else:
        eff_fund_score = fundamental_score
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

    fund_weight = 0.50 if fundamental_score is not None else 0.15
    tech_weight = 0.35 if fundamental_score is not None else 0.65

    if ml_expected_return is None or ml_low_confidence:
        ml_weight = 0.0
        ml_score = 50.0
        reasons_against.append("No promoted/calibrated ML model available for this horizon")
    else:
        ml_weight = 0.15
        ml_score = 50.0 + max(-40.0, min(40.0, ml_expected_return * 200.0))
        reasons_for.append(f"Promoted ML forecast: {ml_expected_return * 100:.1f}%")

    news_weight = max(0.05, 1.0 - fund_weight - tech_weight - ml_weight)
    total_w = fund_weight + tech_weight + news_weight + ml_weight
    composite = (
        fund_weight * eff_fund_score
        + tech_weight * max(0.0, min(100.0, tech_score))
        + news_weight * news_score
        + ml_weight * ml_score
    ) / total_w

    if fundamental_score is not None and fundamental_score < 40.0 and sma_200_ratio < 0.0:
        category = "Sell review" if net_news_sentiment < -0.2 else "Avoid"
    elif (
        fundamental_score is not None
        and composite >= 75.0
        and fundamental_score >= 70.0
        and sma_200_ratio > 0.0
        and vol_63d <= 0.40
    ):
        category = "Strong candidate"
    elif (
        fundamental_score is not None
        and composite >= 65.0
        and fundamental_score >= 60.0
        and vol_63d <= 0.45
    ):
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
    """Build an explainable research recommendation without fabricating ML forecasts."""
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

    raw_fund_score = fund.get("fundamental_score")
    fundamental_score = float(raw_fund_score) if raw_fund_score is not None else None
    sma_200_ratio = float(latest_feat["sma_200_ratio"])
    rsi_14 = float(latest_feat["rsi_14"])
    vol_63d = float(latest_feat["vol_63d"])

    sent_vals = [
        (1.0 if e["sentiment"] == "positive" else (-1.0 if e["sentiment"] == "negative" else 0.0))
        * float(e.get("sentiment_score") or 0.5)
        for e in events
    ]
    net_news_sentiment = sum(sent_vals) / len(sent_vals) if sent_vals else 0.0

    # Load an actual PROMOTED ML model if available; never fabricate one.
    promoted = load_promoted_model(horizon_days=horizon_days, config=config)
    horizon_vol = vol_63d * math.sqrt(horizon_days / 252.0)

    ml_expected_return: float | None = None
    expected_return_range: tuple[float, float] | None = None
    prob_positive: float | None = None
    downside_risk_95: float | None = None
    ml_low_confidence = True
    model_version = ENGINE_VERSION

    if promoted is not None and not latest_feat[list(FEATURE_COLUMNS)].isna().any():
        x_row = feats.iloc[[-1]][list(FEATURE_COLUMNS)]
        ml_expected_return = round(float(promoted["reg_model"].predict(x_row)[0]), 4)
        prob_positive = round(float(promoted["clf_model"].predict_proba(x_row)[0, 1]), 4)
        expected_return_range = (
            round(ml_expected_return - horizon_vol, 4),
            round(ml_expected_return + horizon_vol, 4),
        )
        downside_risk_95 = round(ml_expected_return - 1.65 * horizon_vol, 4)
        ml_low_confidence = False
        model_version = f"{ENGINE_VERSION}+{promoted['model_name']}:{promoted['version']}"

    category, composite, reasons_for, reasons_against = classify_recommendation(
        fundamental_score=fundamental_score,
        sma_200_ratio=sma_200_ratio,
        rsi_14=rsi_14,
        vol_63d=vol_63d,
        net_news_sentiment=net_news_sentiment,
        ml_expected_return=ml_expected_return,
        ml_low_confidence=ml_low_confidence,
    )

    if fundamental_score is None:
        confidence_level = "INSUFFICIENT_DATA"
    elif ml_low_confidence or len(events) == 0:
        confidence_level = "LOW"
    else:
        confidence_level = "MEDIUM"

    return {
        "symbol": sec["symbol"],
        "company_name": sec["company_name"],
        "sector": sec.get("sector"),
        "reference_price": px.get("close_price"),
        "reference_date": px.get("trade_date"),
        "category": category,
        "composite_score": composite,
        "horizon_days": horizon_days,
        "ml_forecast_available": not ml_low_confidence,
        "expected_return": ml_expected_return,
        "expected_return_range": expected_return_range,
        "prob_positive": prob_positive,
        "prob_outperform_benchmark": None,
        "annualized_volatility": round(vol_63d, 4),
        "downside_risk_95": downside_risk_95,
        "confidence_level": confidence_level,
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
        "model_version": model_version,
        "data_as_of": ref_date.isoformat(),
    }
