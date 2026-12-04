"""Wilder's RSI(14) calculation using standard Wilder smoothing (RMA / EWMA alpha=1/period)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import RSI_PERIOD


def calculate_wilder_rsi(close: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    """Calculate Wilder's Relative Strength Index (RSI) directly from daily Close prices.

    Method:
    - Price changes: delta = close.diff()
    - Gains: max(delta, 0), Losses: max(-delta, 0)
    - Initial average gain/loss at index `period` = simple mean of first `period` changes
    - Subsequent values use Wilder's RMA (EWMA with alpha = 1 / period):
        avg_t = (avg_{t-1} * (period - 1) + value_t) / period
    - RS = avg_gain / avg_loss
    - RSI = 100 - (100 / (1 + RS))

    Returns a float Series aligned with `close.index` (NaN for the first `period` entries).
    """
    if not isinstance(close, pd.Series):
        close = pd.Series(close, dtype="float64")

    values = close.astype("float64").to_numpy()
    n = len(values)
    rsi = np.full(n, np.nan, dtype="float64")

    if n <= period:
        return pd.Series(rsi, index=close.index, name=f"RSI_{period}")

    deltas = np.diff(values)
    gains = np.where(deltas > 0.0, deltas, 0.0)
    losses = np.where(deltas < 0.0, -deltas, 0.0)

    # First average (index `period` in `values` corresponds to `deltas[:period]`)
    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))

    def _compute_rsi_value(ag: float, al: float) -> float:
        if al == 0.0 and ag == 0.0:
            return 50.0
        if al == 0.0:
            return 100.0
        rs = ag / al
        return 100.0 - (100.0 / (1.0 + rs))

    rsi[period] = _compute_rsi_value(avg_gain, avg_loss)

    alpha = 1.0 / period
    one_minus_alpha = 1.0 - alpha

    for i in range(period, len(deltas)):
        avg_gain = one_minus_alpha * avg_gain + alpha * gains[i]
        avg_loss = one_minus_alpha * avg_loss + alpha * losses[i]
        rsi[i + 1] = _compute_rsi_value(avg_gain, avg_loss)

    return pd.Series(rsi, index=close.index, name=f"RSI_{period}")
