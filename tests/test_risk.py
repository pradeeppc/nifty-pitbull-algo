import pandas as pd
import pytest

from pitbull.config import RiskConfig
from pitbull.risk import RiskManager


@pytest.fixture
def rm():
    cfg = RiskConfig(
        initial_capital=100_000,
        risk_per_trade_inr=0.0,
        risk_per_trade_pct=1.0,
        max_deploy_pct=25.0,
        max_lots=0,
        daily_loss_limit_pct=3.0,
        daily_profit_lock_pct=6.0,
        max_trades_per_day=4,
        loss_streak_cooldown=2,
    )
    manager = RiskManager(cfg)
    manager.start_day(pd.Timestamp("2024-01-01").date())
    return manager


def test_sizing_respects_risk_budget(rm):
    # Risk 1% of 100k = 1000. Stop loses (100-70)=30 per unit * 75 lot = 2250/lot.
    result = rm.size_position(entry_premium=100, stop_premium=70, lot_size=75)
    # floor(1000 / 2250) = 0 -> risk-capped to zero; widen the stop to size up.
    assert result.lots == 0

    result2 = rm.size_position(entry_premium=100, stop_premium=95, lot_size=75)
    # per-lot risk = 5*75 = 375 -> floor(1000/375) = 2 lots (deploy cap allows it).
    assert result2.lots == 2


def test_max_deploy_caps_lots():
    cfg = RiskConfig(
        initial_capital=100_000,
        risk_per_trade_inr=0.0,
        risk_per_trade_pct=1.0,
        max_deploy_pct=30.0,
        max_lots=0,
    )
    rm = RiskManager(cfg)
    # Tiny per-unit risk (0.3) would allow many lots on risk budget; 30% deploy binds.
    result = rm.size_position(entry_premium=10, stop_premium=9.7, lot_size=75)
    assert result.lots == 40


def test_daily_loss_limit_halts_trading(rm):
    rm.record_trade(-3100)  # exceeds 3% of 100k
    allowed, reason = rm.can_open()
    assert not allowed
    assert reason == "daily_loss_limit"


def test_loss_streak_cooldown(rm):
    rm.record_trade(-100)
    rm.record_trade(-100)
    allowed, reason = rm.can_open()
    assert not allowed
    assert reason == "loss_streak_cooldown"


def test_win_resets_loss_streak(rm):
    rm.record_trade(-100)
    rm.record_trade(50)  # a win resets the streak
    allowed, _ = rm.can_open()
    assert allowed


def test_max_lots_cap():
    cfg = RiskConfig(initial_capital=100_000, risk_per_trade_inr=10_000, max_lots=3)
    rm = RiskManager(cfg)
    result = rm.size_position(entry_premium=100, stop_premium=95, lot_size=65)
    assert result.lots == 3


def test_fixed_inr_risk_budget():
    cfg = RiskConfig(initial_capital=100_000, risk_per_trade_inr=8_000, risk_per_trade_pct=0.0)
    rm = RiskManager(cfg)
    # per-lot risk = 5 * 65 = 325 -> floor(8000/325) = 24, deploy cap binds lower
    result = rm.size_position(entry_premium=100, stop_premium=95, lot_size=65)
    assert result.risk_amount == 8_000
    assert result.lots == 4  # 30k deploy / (100*65) = 4


def test_day_rollover_resets_counters(rm):
    rm.record_trade(-3100)
    assert not rm.can_open()[0]
    rm.on_bar(pd.Timestamp("2024-01-02 09:15"))
    allowed, _ = rm.can_open()
    assert allowed


def test_max_trades_per_day_counts_wins_and_losses():
    cfg = RiskConfig(
        initial_capital=100_000,
        max_trades_per_day=3,
        daily_loss_limit_pct=0,
        daily_profit_lock_pct=0,
        loss_streak_cooldown=0,
    )
    rm = RiskManager(cfg)
    rm.start_day(pd.Timestamp("2024-01-01").date())
    rm.record_trade(-5000)
    rm.record_trade(8000)
    allowed, _ = rm.can_open()
    assert allowed
    rm.record_trade(-2000)
    allowed, reason = rm.can_open()
    assert not allowed
    assert reason == "max_trades_per_day"
