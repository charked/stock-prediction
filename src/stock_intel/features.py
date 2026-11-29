"""Leak-free quantitative feature engineering and forward target computation."""

from typing import Sequence

import numpy as np
import pandas as pd

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection

HORIZONS: tuple[int, ...] = (63, 126, 252)


def load_price_series(
    symbol: str,
    exchange: str = "NSE",
    config: DatabaseConfig | None = None,
) -> pd.DataFrame:
    """Load chronologically ordered adjusted price and volume series for a symbol."""
    sql = """
        SELECT dp.trade_date,
               COALESCE(dp.adj_close, dp.close_price)::float8 AS price,
               dp.volume::float8 AS volume
        FROM daily_prices dp
        JOIN securities s ON s.id = dp.security_id
        WHERE s.exchange = %s AND s.symbol = %s
        ORDER BY dp.trade_date ASC;
    """
    with get_connection(config) as conn:
        rows = conn.execute(sql, (exchange, symbol)).fetchall()

    if not rows:
        return pd.DataFrame(columns=["price", "volume"])

    df = pd.DataFrame(rows, columns=["trade_date", "price", "volume"])
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df.set_index("trade_date").sort_index()


def _compute_rsi(price: pd.Series, window: int = 14) -> pd.Series:
    """Compute Wilder's RSI using strictly backward-looking exponential smoothing."""
    delta = price.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    avg_loss = loss.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # When avg_loss is 0 and avg_gain > 0, RSI is 100.
    rsi = rsi.where(avg_loss != 0.0, 100.0)
    return rsi.where(avg_gain.notna() & avg_loss.notna())


def compute_technical_features(
    stock_df: pd.DataFrame,
    benchmark_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute strictly backward-looking technical and benchmark-relative features."""
    price = stock_df["price"].astype(float)
    volume = stock_df["volume"].astype(float)
    daily_ret = price.pct_change()

    features = pd.DataFrame(index=stock_df.index)

    for period in (5, 21, 63, 126, 252):
        features[f"ret_{period}d"] = price.pct_change(period)

    for window in (20, 50, 200):
        sma = price.rolling(window=window, min_periods=window).mean()
        features[f"sma_{window}_ratio"] = (price / sma) - 1.0

    features["rsi_14"] = _compute_rsi(price, window=14)

    ema_12 = price.ewm(span=12, adjust=False, min_periods=12).mean()
    ema_26 = price.ewm(span=26, adjust=False, min_periods=26).mean()
    macd = ema_12 - ema_26
    macd_signal = macd.ewm(span=9, adjust=False, min_periods=9).mean()
    features["macd"] = macd
    features["macd_signal"] = macd_signal
    features["macd_hist"] = macd - macd_signal

    for window in (21, 63):
        features[f"vol_{window}d"] = (
            daily_ret.rolling(window=window, min_periods=window).std() * np.sqrt(252.0)
        )

    vol_avg_20 = volume.rolling(window=20, min_periods=20).mean().replace(0.0, np.nan)
    features["vol_ratio_20d"] = volume / vol_avg_20

    if benchmark_df is not None and not benchmark_df.empty:
        bench_price = (
            benchmark_df["price"]
            .astype(float)
            .reindex(stock_df.index)
            .ffill()
        )
        features["rel_ret_63d"] = features["ret_63d"] - bench_price.pct_change(63)
        features["rel_ret_252d"] = features["ret_252d"] - bench_price.pct_change(252)

    return features


def compute_forward_targets(
    stock_df: pd.DataFrame,
    benchmark_df: pd.DataFrame | None = None,
    horizons: tuple[int, ...] = HORIZONS,
) -> pd.DataFrame:
    """Compute future return targets for supervised training (never use as features)."""
    price = stock_df["price"].astype(float)
    targets = pd.DataFrame(index=stock_df.index)

    bench_price: pd.Series | None = None
    if benchmark_df is not None and not benchmark_df.empty:
        bench_price = (
            benchmark_df["price"]
            .astype(float)
            .reindex(stock_df.index)
            .ffill()
        )

    for h in horizons:
        stock_fwd = (price.shift(-h) / price) - 1.0
        targets[f"target_ret_{h}d"] = stock_fwd
        if bench_price is not None:
            bench_fwd = (bench_price.shift(-h) / bench_price) - 1.0
            targets[f"target_excess_{h}d"] = stock_fwd - bench_fwd

    return targets


def build_feature_dataset(
    symbols: Sequence[str],
    config: DatabaseConfig | None = None,
) -> pd.DataFrame:
    """Build a combined feature + target dataset for the given NSE equity symbols."""
    benchmark_df = load_price_series("NIFTY50", exchange="NSE_INDEX", config=config)
    frames: list[pd.DataFrame] = []

    for symbol in symbols:
        stock_df = load_price_series(symbol, exchange="NSE", config=config)
        if stock_df.empty:
            continue
        feats = compute_technical_features(stock_df, benchmark_df=benchmark_df)
        targs = compute_forward_targets(stock_df, benchmark_df=benchmark_df)
        combined = pd.concat([feats, targs], axis=1)
        combined.insert(0, "symbol", symbol)
        combined = combined.reset_index()
        frames.append(combined)

    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)
