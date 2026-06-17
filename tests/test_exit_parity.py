"""Backtester vs evaluate_position_exit parity on volatile same-bar scenarios."""

from __future__ import annotations

import copy
from datetime import time

import pandas as pd

from pitbull.backtest import Backtester, Position
from pitbull.exits import evaluate_position_exit
from pitbull.presets import default_config
from pitbull.signals import SIGNAL_CALL


def _ce_position(entry_spot: float = 100.0, stop_spot: float = 90.0) -> Position:
    return Position(
        direction=SIGNAL_CALL,
        strike=22_000.0,
        entry_time=pd.Timestamp("2026-01-06 10:00:00"),
        entry_spot=entry_spot,
        entry_premium=50.0,
        iv=0.15,
        lot_size=65,
        total_lots=2,
        remaining_lots=2,
        stop_spot=stop_spot,
        risk_points=abs(entry_spot - stop_spot),
        favorable_extreme=entry_spot,
    )


def _row(high: float, low: float, close: float, atr: float = 10.0) -> pd.Series:
    return pd.Series({"high": high, "low": low, "close": close, "atr": atr, "vix": 15.0})


def _live_decision(pos: Position, row: pd.Series, ts: pd.Timestamp, **kw):
    cfg = default_config()
    return evaluate_position_exit(
        direction=pos.direction,
        entry_spot=pos.entry_spot,
        entry_premium=pos.entry_premium,
        entry_time=pos.entry_time,
        stop_spot=pos.stop_spot,
        bar_high=float(row["high"]),
        bar_low=float(row["low"]),
        bar_close=float(row["close"]),
        ltp=55.0,
        ts=ts,
        square_off_time=time(15, 15),
        cfg=cfg,
        partial_done=pos.partial_done,
        remaining_lots=pos.remaining_lots,
        total_lots=pos.total_lots,
        **kw,
    )


def _backtest_exit(pos: Position, row: pd.Series, ts: pd.Timestamp) -> str:
    bt = Backtester(default_config())
    rec = bt._manage(pos, row, ts)
    assert rec is not None
    return rec["exit_reason"]


def test_stop_wins_when_bar_spans_stop_and_2r_target():
    """3+ ATR bar: low tags stop, high tags 2R — stop must win (conservative)."""
    pos = _ce_position()
    row = _row(high=125.0, low=85.0, close=120.0)  # stop 90, 2R 120
    ts = pd.Timestamp("2026-01-06 11:00:00")

    live = _live_decision(pos, row, ts)
    assert live is not None
    assert live.reason == "stop"
    assert _backtest_exit(pos, row, ts) == "stop"


def test_stop_wins_when_bar_spans_stop_partial_and_target():
    """Bar touches stop, 1R partial, and 2R in one candle — still stop-first."""
    pos = _ce_position()
    row = _row(high=130.0, low=88.0, close=115.0)  # 1R=110, 2R=120
    ts = pd.Timestamp("2026-01-06 11:00:00")

    live = _live_decision(pos, row, ts)
    assert live is not None
    assert live.reason == "stop"
    assert _backtest_exit(pos, row, ts) == "stop"


def test_partial_before_target_when_stop_not_hit():
    row = _row(high=112.0, low=95.0, close=111.0)
    ts = pd.Timestamp("2026-01-06 11:00:00")

    live = _live_decision(_ce_position(), row, ts)
    assert live is not None
    assert live.reason == "partial"

    bt_pos = _ce_position()
    bt = Backtester(default_config())
    assert bt._manage(bt_pos, row, ts) is None  # partial books, position stays open
    assert bt_pos.partial_done
    assert bt_pos.remaining_lots == 1


def test_target_after_partial_breakeven_stop():
    row = _row(high=121.0, low=100.5, close=120.0)
    ts = pd.Timestamp("2026-01-06 11:05:00")

    pos = _ce_position()
    pos.partial_done = True
    pos.remaining_lots = 1
    pos.stop_spot = pos.entry_spot

    live = _live_decision(copy.deepcopy(pos), row, ts)
    assert live is not None
    assert live.reason == "target"
    assert _backtest_exit(copy.deepcopy(pos), row, ts) == "target"


def test_no_exit_on_entry_bar_even_if_range_touches_stop():
    pos = _ce_position()
    row = _row(high=105.0, low=85.0, close=92.0)
    ts = pos.entry_time  # same bar as entry

    live = _live_decision(pos, row, ts)
    assert live is None


def test_breakeven_stop_after_partial_on_adverse_retrace():
    pos = _ce_position()
    pos.partial_done = True
    pos.remaining_lots = 1
    pos.stop_spot = pos.entry_spot
    row = _row(high=108.0, low=99.0, close=100.0)
    ts = pd.Timestamp("2026-01-06 11:10:00")

    live = _live_decision(pos, row, ts)
    assert live is not None
    assert live.reason == "stop"
    assert _backtest_exit(pos, row, ts) == "stop"
