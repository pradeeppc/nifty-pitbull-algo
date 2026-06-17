"""Default strategy configuration for backtest and live paper trading."""

from __future__ import annotations

from dataclasses import replace

from .config import BacktestConfig, RiskConfig, StrategyConfig

RISK_REFERENCE_CAPITAL = 100_000.0
RISK_REFERENCE_INR = 8_000.0


def risk_inr_for_capital(capital: float) -> float:
    """Fixed ₹ risk scaled from the 8k @ 1L reference."""
    return RISK_REFERENCE_INR * capital / RISK_REFERENCE_CAPITAL


def default_config(capital: float = 100_000.0) -> BacktestConfig:
    """EMA20 + VWAP pullback, morning window, gap/resume/expiry filters, 1R/2R exits."""
    risk_inr = risk_inr_for_capital(capital)
    daily_loss_pct = 100.0 * 2.0 * risk_inr / capital
    return BacktestConfig(
        strategy=StrategyConfig(),
        risk=RiskConfig(
            initial_capital=capital,
            risk_per_trade_inr=risk_inr,
            risk_per_trade_pct=0.0,
            max_deploy_pct=30.0,
            atr_stop_mult=1.5,
            use_partial_book=True,
            partial_book_r=1.0,
            partial_book_frac=0.5,
            use_hard_target=True,
            hard_target_r=2.0,
            expiry_day_size_frac=0.5,
            expiry_day_full_size_until="10:30",
            daily_loss_limit_pct=daily_loss_pct,
        ),
    )


def resolve_preset(name: str = "live_prep", capital: float = 100_000.0) -> BacktestConfig:
    """Return the strategy config (name ignored; single strategy)."""
    _ = name
    return default_config(capital)
