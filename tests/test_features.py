"""Unit, leakage, and integration tests for Phase 5 feature engineering."""

import numpy as np
import pandas as pd

from stock_intel.features import (
    build_feature_dataset,
    compute_forward_targets,
    compute_technical_features,
)
from stock_intel.sample_backfill import SAMPLE_EQUITIES


def _make_synthetic_prices(n_days: int = 300, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-01", periods=n_days)
    returns = rng.normal(loc=0.0005, scale=0.015, size=n_days)
    prices = 100.0 * np.cumprod(1.0 + returns)
    volumes = rng.integers(100_000, 1_000_000, size=n_days)
    return pd.DataFrame({"price": prices, "volume": volumes}, index=dates)


def test_no_lookahead_leakage_in_features() -> None:
    """Changing future prices after date t must never alter any feature on or before t."""
    stock_orig = _make_synthetic_prices(300, seed=1)
    bench_orig = _make_synthetic_prices(300, seed=2)

    cutoff = stock_orig.index[250]
    stock_shocked = stock_orig.copy()
    bench_shocked = bench_orig.copy()
    stock_shocked.loc[stock_shocked.index > cutoff, "price"] *= 5.0
    bench_shocked.loc[bench_shocked.index > cutoff, "price"] *= 0.2

    feats_orig = compute_technical_features(stock_orig, bench_orig).loc[:cutoff]
    feats_shocked = compute_technical_features(stock_shocked, bench_shocked).loc[:cutoff]

    pd.testing.assert_frame_equal(feats_orig, feats_shocked)


def test_forward_targets_calculation() -> None:
    dates = pd.bdate_range("2025-01-01", periods=70)
    stock = pd.DataFrame({"price": np.linspace(100.0, 169.0, 70), "volume": 1000}, index=dates)
    targets = compute_forward_targets(stock, horizons=(63,))
    # At index 0, price is 100.0; at index 63, price is 163.0 -> +63% return.
    assert np.isclose(targets["target_ret_63d"].iloc[0], 0.63)
    # Last 63 rows cannot know future 63-day return -> must be NaN.
    assert targets["target_ret_63d"].iloc[-63:].isna().all()


def test_build_feature_dataset_from_postgres() -> None:
    """Verify reproducible feature + target dataset from our PostgreSQL sample stocks."""
    df = build_feature_dataset(SAMPLE_EQUITIES)
    assert not df.empty
    assert set(df["symbol"].unique()) == set(SAMPLE_EQUITIES)

    feature_cols = [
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
    ]
    complete_features = df.dropna(subset=feature_cols)
    # With ~741 days per stock and 252-day warmup, each stock has ~480+ complete feature rows.
    assert len(complete_features) > 2000
    assert (complete_features["rsi_14"] >= 0.0).all()
    assert (complete_features["rsi_14"] <= 100.0).all()
