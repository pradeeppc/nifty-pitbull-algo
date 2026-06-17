"""Shared exit rules for backtest and live paper trading."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import BacktestConfig, StrategyConfig
from .signals import SIGNAL_CALL


@dataclass(frozen=True)
class ExitDecision:
    reason: str
    exit_premium: float | None = None
    partial_frac: float = 1.0


def is_expiry_day(ts: pd.Timestamp, expiry_weekday: int) -> bool:
    return ts.weekday() == expiry_weekday


def expiry_time_exit_due(
    ts: pd.Timestamp,
    entry_time: pd.Timestamp,
    entry_premium: float,
    current_premium: float,
    cfg: BacktestConfig,
) -> bool:
    r, o = cfg.risk, cfg.option
    if not r.use_expiry_time_exit:
        return False
    if not is_expiry_day(ts, o.expiry_weekday):
        return False
    deadline = pd.Timestamp(f"{ts.date()} {r.expiry_profit_deadline}")
    if ts < deadline:
        return False
    if entry_time.date() != ts.date():
        return False
    return current_premium <= entry_premium


def index_r_levels(
    entry_spot: float,
    stop_spot: float,
    direction: str,
    cfg: BacktestConfig,
) -> tuple[float, float, float]:
    """Return (risk_points, partial_target_spot, hard_target_spot) on the index."""
    risk_points = abs(entry_spot - stop_spot)
    r = cfg.risk
    is_call = direction in ("CE", SIGNAL_CALL)
    if is_call:
        partial = entry_spot + r.partial_book_r * risk_points
        hard = entry_spot + r.hard_target_r * risk_points
    else:
        partial = entry_spot - r.partial_book_r * risk_points
        hard = entry_spot - r.hard_target_r * risk_points
    return risk_points, partial, hard


def _is_call(direction: str) -> bool:
    return direction in ("CE", SIGNAL_CALL)


def index_stop_hit(
    direction: str,
    bar_high: float,
    bar_low: float,
    stop_spot: float,
) -> bool:
    if _is_call(direction):
        return bar_low <= stop_spot
    return bar_high >= stop_spot


def index_partial_hit(
    direction: str,
    bar_high: float,
    bar_low: float,
    partial_target: float,
) -> bool:
    if _is_call(direction):
        return bar_high >= partial_target
    return bar_low <= partial_target


def index_target_hit(
    direction: str,
    bar_high: float,
    bar_low: float,
    hard_target: float,
) -> bool:
    if _is_call(direction):
        return bar_high >= hard_target
    return bar_low <= hard_target


def evaluate_position_exit(
    *,
    direction: str,
    entry_spot: float,
    entry_premium: float,
    entry_time: pd.Timestamp,
    stop_spot: float,
    bar_high: float,
    bar_low: float,
    bar_close: float,
    ltp: float,
    ts: pd.Timestamp,
    square_off_time,
    cfg: BacktestConfig,
    partial_done: bool = False,
    remaining_lots: int = 1,
    total_lots: int = 1,
) -> ExitDecision | None:
    """Index R-multiple exits (1R partial, 2R target)."""
    if ts.time() >= square_off_time:
        return ExitDecision("square_off", ltp)

    _, partial_target, hard_target = index_r_levels(entry_spot, stop_spot, direction, cfg)
    stop_hit = index_stop_hit(direction, bar_high, bar_low, stop_spot)
    if ts <= entry_time:
        stop_hit = False

    if stop_hit:
        return ExitDecision("stop", ltp)

    if expiry_time_exit_due(ts, entry_time, entry_premium, ltp, cfg):
        return ExitDecision("expiry_time", ltp)

    r = cfg.risk
    if (
        r.use_partial_book
        and not partial_done
        and total_lots > 1
        and index_partial_hit(direction, bar_high, bar_low, partial_target)
    ):
        partial_lots = max(1, int(round(total_lots * r.partial_book_frac)))
        if partial_lots < remaining_lots:
            return ExitDecision("partial", ltp, partial_frac=r.partial_book_frac)

    if r.use_hard_target and index_target_hit(direction, bar_high, bar_low, hard_target):
        return ExitDecision("target", ltp)

    return None


def evaluate_live_exit(
    *,
    direction: str,
    entry_premium: float,
    entry_time: pd.Timestamp,
    ltp: float,
    stop_premium: float,
    ts: pd.Timestamp,
    square_off_time,
    cfg: BacktestConfig,
    partial_done: bool = False,
    remaining_lots: int = 1,
    entry_spot: float | None = None,
    stop_spot: float | None = None,
    bar_high: float | None = None,
    bar_low: float | None = None,
    bar_close: float | None = None,
    total_lots: int = 1,
) -> ExitDecision | None:
    """Bar-close or intrabar exit. Uses index R-levels when spot OHLC is provided."""
    if entry_spot is not None and stop_spot is not None:
        hi = bar_high if bar_high is not None else entry_spot
        lo = bar_low if bar_low is not None else entry_spot
        close = bar_close if bar_close is not None else entry_spot
        return evaluate_position_exit(
            direction=direction,
            entry_spot=entry_spot,
            entry_premium=entry_premium,
            entry_time=entry_time,
            stop_spot=stop_spot,
            bar_high=hi,
            bar_low=lo,
            bar_close=close,
            ltp=ltp,
            ts=ts,
            square_off_time=square_off_time,
            cfg=cfg,
            partial_done=partial_done,
            remaining_lots=remaining_lots,
            total_lots=total_lots,
        )

    if ts.time() >= square_off_time:
        return ExitDecision("square_off", ltp)
    if ltp <= stop_premium:
        return ExitDecision("stop_premium", ltp)
    if expiry_time_exit_due(ts, entry_time, entry_premium, ltp, cfg):
        return ExitDecision("expiry_time", ltp)
    return None


def pcr_allows_direction(pcr: float, direction: str, cfg: StrategyConfig) -> bool:
    if not cfg.use_pcr_filter:
        return True
    if pcr_in_dead_zone(pcr, cfg):
        return False
    if direction == "CE":
        return pcr >= cfg.pcr_bull_min
    if direction == "PE":
        return pcr <= cfg.pcr_bear_max
    return False


def pcr_in_dead_zone(pcr: float, cfg: StrategyConfig) -> bool:
    if not cfg.use_pcr_filter:
        return False
    return cfg.pcr_bear_max < pcr < cfg.pcr_bull_min
