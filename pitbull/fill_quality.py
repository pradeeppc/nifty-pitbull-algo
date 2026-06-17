"""Measure option fill quality vs index R-multiples (live paper forward test)."""

from __future__ import annotations

from dataclasses import dataclass

from .signals import SIGNAL_CALL


def favorable_index_move(direction: str, entry_spot: float, exit_spot: float) -> float:
    if direction in ("CE", SIGNAL_CALL):
        return exit_spot - entry_spot
    return entry_spot - exit_spot


def index_r_achieved(
    direction: str,
    entry_spot: float,
    exit_spot: float,
    risk_points: float,
) -> float:
    if risk_points <= 0:
        return 0.0
    return favorable_index_move(direction, entry_spot, exit_spot) / risk_points


def premium_r_achieved(
    entry_premium: float,
    exit_premium: float,
    stop_premium: float,
) -> float:
    per_unit_risk = max(entry_premium - stop_premium, 1e-6)
    return (exit_premium - entry_premium) / per_unit_risk


def realized_multiple(index_r: float, premium_r: float, min_index_r: float = 0.05) -> float | None:
    """Premium R delivered per index R moved (1.0 = perfect tracking)."""
    if abs(index_r) < min_index_r:
        return None
    return round(premium_r / index_r, 3)


@dataclass(frozen=True)
class FillQualityMetrics:
    index_r: float
    premium_r: float
    realized_multiple: float | None
    entry_spot: float
    exit_spot: float
    entry_premium: float
    exit_premium: float


def compute_fill_quality(
    *,
    direction: str,
    entry_spot: float,
    exit_spot: float,
    risk_points: float,
    entry_premium: float,
    exit_premium: float,
    initial_stop_premium: float,
) -> FillQualityMetrics:
    idx_r = round(index_r_achieved(direction, entry_spot, exit_spot, risk_points), 3)
    prem_r = round(premium_r_achieved(entry_premium, exit_premium, initial_stop_premium), 3)
    mult = realized_multiple(idx_r, prem_r)
    return FillQualityMetrics(
        index_r=idx_r,
        premium_r=prem_r,
        realized_multiple=mult,
        entry_spot=entry_spot,
        exit_spot=exit_spot,
        entry_premium=entry_premium,
        exit_premium=exit_premium,
    )
