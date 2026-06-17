"""Expiry-day and session sizing helpers."""

from __future__ import annotations

import pandas as pd

from .config import BacktestConfig
from .exits import is_expiry_day
from .timing import parse_hhmm


def expiry_day_size_scale(ts: pd.Timestamp, cfg: BacktestConfig) -> float:
    """Return size multiplier for weekly expiry day (full size early, reduced later)."""
    if not is_expiry_day(ts, cfg.option.expiry_weekday):
        return 1.0
    until = cfg.risk.expiry_day_full_size_until.strip()
    if until:
        cutoff = parse_hhmm(until)
        if ts.time() < cutoff:
            return 1.0
    frac = cfg.risk.expiry_day_size_frac
    return frac if frac > 0 else 1.0
