import pandas as pd
from datetime import time

from pitbull.config import BacktestConfig, StrategyConfig
from pitbull.exits import (
    evaluate_live_exit,
    evaluate_position_exit,
    expiry_time_exit_due,
    index_r_levels,
    pcr_allows_direction,
    pcr_in_dead_zone,
)


def test_pcr_dead_zone():
    cfg = StrategyConfig(use_pcr_filter=True, pcr_bull_min=1.0, pcr_bear_max=0.7)
    assert pcr_in_dead_zone(0.85, cfg)
    assert not pcr_allows_direction(0.85, "CE", cfg)
    assert not pcr_allows_direction(0.85, "PE", cfg)
    assert pcr_allows_direction(1.1, "CE", cfg)
    assert pcr_allows_direction(0.6, "PE", cfg)


def test_expiry_time_exit_when_not_in_profit():
    cfg = BacktestConfig()
    entry = pd.Timestamp("2026-06-16 10:00:00")
    ts = pd.Timestamp("2026-06-16 13:05:00")
    assert expiry_time_exit_due(ts, entry, 100.0, 95.0, cfg)
    assert not expiry_time_exit_due(ts, entry, 100.0, 105.0, cfg)
    assert not expiry_time_exit_due(
        pd.Timestamp("2026-06-15 13:05:00"), entry, 100.0, 95.0, cfg
    )


def test_index_stop_exit():
    cfg = BacktestConfig()
    ts = pd.Timestamp("2026-06-16 11:00:00")
    entry = pd.Timestamp("2026-06-16 10:00:00")
    d = evaluate_position_exit(
        direction="CE",
        entry_spot=100.0,
        entry_premium=50.0,
        entry_time=entry,
        stop_spot=90.0,
        bar_high=101.0,
        bar_low=89.0,
        bar_close=91.0,
        ltp=45.0,
        ts=ts,
        square_off_time=time(15, 15),
        cfg=cfg,
        partial_done=False,
        remaining_lots=2,
        total_lots=2,
    )
    assert d is not None
    assert d.reason == "stop"


def test_index_hold_when_stop_not_touched():
    cfg = BacktestConfig()
    ts = pd.Timestamp("2026-06-16 11:00:00")
    entry = pd.Timestamp("2026-06-16 10:00:00")
    d = evaluate_position_exit(
        direction="CE",
        entry_spot=100.0,
        entry_premium=50.0,
        entry_time=entry,
        stop_spot=90.0,
        bar_high=101.0,
        bar_low=95.0,
        bar_close=99.0,
        ltp=55.0,
        ts=ts,
        square_off_time=time(15, 15),
        cfg=cfg,
        partial_done=False,
        remaining_lots=2,
        total_lots=2,
    )
    assert d is None


def test_index_partial_then_breakeven_stop():
    cfg = BacktestConfig()
    ts = pd.Timestamp("2026-06-16 11:00:00")
    entry = pd.Timestamp("2026-06-16 10:00:00")
    _, partial, hard = index_r_levels(100.0, 90.0, "CE", cfg)
    assert partial == 110.0
    assert hard == 120.0
    d = evaluate_position_exit(
        direction="CE",
        entry_spot=100.0,
        entry_premium=50.0,
        entry_time=entry,
        stop_spot=90.0,
        bar_high=111.0,
        bar_low=100.0,
        bar_close=110.5,
        ltp=60.0,
        ts=ts,
        square_off_time=time(15, 15),
        cfg=cfg,
        partial_done=False,
        remaining_lots=2,
        total_lots=2,
    )
    assert d is not None
    assert d.reason == "partial"
    assert d.partial_frac == 0.5


def test_index_target_exit():
    cfg = BacktestConfig()
    ts = pd.Timestamp("2026-06-16 11:00:00")
    entry = pd.Timestamp("2026-06-16 10:00:00")
    d = evaluate_position_exit(
        direction="CE",
        entry_spot=100.0,
        entry_premium=50.0,
        entry_time=entry,
        stop_spot=90.0,
        bar_high=121.0,
        bar_low=115.0,
        bar_close=120.0,
        ltp=80.0,
        ts=ts,
        square_off_time=time(15, 15),
        cfg=cfg,
        partial_done=True,
        remaining_lots=1,
        total_lots=2,
    )
    assert d is not None
    assert d.reason == "target"


def test_live_exit_premium_fallback_without_index():
    cfg = BacktestConfig()
    ts = pd.Timestamp("2026-06-16 11:00:00")
    entry = pd.Timestamp("2026-06-16 10:00:00")
    d = evaluate_live_exit(
        direction="CE",
        entry_premium=100.0,
        entry_time=entry,
        ltp=50.0,
        stop_premium=60.0,
        ts=ts,
        square_off_time=time(15, 15),
        cfg=cfg,
        partial_done=False,
        remaining_lots=2,
    )
    assert d is not None
    assert d.reason == "stop_premium"
