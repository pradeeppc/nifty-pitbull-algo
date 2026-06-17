"""Stop placement helpers shared by backtest and paper trader."""

from __future__ import annotations

import pandas as pd

from .config import RiskConfig
from .signals import SIGNAL_CALL


def stop_spot_for_entry(direction: str, row: pd.Series, risk: RiskConfig) -> float:
    """Index stop level at entry (ATR multiple from close)."""
    spot = float(row["close"])
    atr = float(row["atr"])
    if not atr > 0:
        atr = max(abs(float(row["high"]) - float(row["low"])), 1e-6)
    mult = risk.atr_stop_mult
    if direction == SIGNAL_CALL:
        return spot - mult * atr
    return spot + mult * atr
