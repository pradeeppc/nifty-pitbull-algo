"""Central configuration for the Pit Bull intraday options strategy."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StrategyConfig:
    """EMA20 + VWAP pullback on the NIFTY index (morning window, ADX 40–55)."""

    interval_minutes: int = 5
    trend_ema: int = 20

    adx_period: int = 14
    adx_threshold: float = 40.0
    adx_max: float = 55.0

    atr_period: int = 14

    pullback_tol_atr: float = 0.5
    pullback_waterfall_atr: float = 1.0
    pullback_require_rising_adx: bool = True
    pullback_adx_rise_bars: int = 1
    use_futures_vwap: bool = True
    pullback_require_resume_volume: bool = False
    pullback_min_volume_ratio: float = 1.2
    pullback_volume_lookback: int = 10

    use_resumption_quality: bool = True
    resumption_min_range_atr: float = 0.5
    resumption_min_body_frac: float = 0.3
    resumption_min_close_frac: float = 0.7

    use_gap_filter: bool = True
    gap_pct_threshold: float = 0.005
    gap_mode: str = "direction_only"
    gap_pause_minutes: int = 60

    expiry_weekday: int = 1
    expiry_day_pullback_tol_mult: float = 1.6
    expiry_day_entry_cutoff: str = "12:00"

    use_pcr_filter: bool = False
    pcr_bull_min: float = 1.0
    pcr_bear_max: float = 0.7

    use_oi_writer_filter: bool = False
    oi_writer_band: float = 500.0
    writer_atm_put_min_ratio: float = 1.0
    writer_atm_call_min_ratio: float = 1.0
    writer_wall_pts: float = 150.0
    writer_wall_oi_ratio: float = 1.5
    writer_block_call_wall: bool = True
    writer_block_put_wall: bool = True

    entry_windows: tuple[tuple[str, str], ...] = (("09:30", "11:00"),)
    square_off: str = "15:15"
    session_open_time: str = "09:15"

    max_vix: float = 30.0
    use_vix_for_iv: bool = True
    default_iv: float = 0.13


@dataclass(frozen=True)
class RiskConfig:
    """Money-management parameters."""

    initial_capital: float = 100_000.0
    risk_per_trade_inr: float = 8_000.0
    risk_per_trade_pct: float = 8.0

    max_lots: int = 0
    max_deploy_pct: float = 30.0
    atr_stop_mult: float = 1.5

    use_partial_book: bool = True
    partial_book_r: float = 1.0
    partial_book_frac: float = 0.5

    use_trailing: bool = False
    trail_atr_mult: float = 2.0

    use_hard_target: bool = True
    hard_target_r: float = 2.0

    use_expiry_time_exit: bool = True
    expiry_profit_deadline: str = "13:00"

    max_trades_per_day: int = 3
    daily_loss_limit_pct: float = 0.0
    daily_profit_lock_pct: float = 0.0
    loss_streak_cooldown: int = 0

    cost_per_trade_pct: float = 0.5

    intrabar_stop_check: bool = True
    intrabar_poll_seconds: int = 20

    expiry_day_size_frac: float = 1.0
    expiry_day_full_size_until: str = ""


@dataclass(frozen=True)
class OptionConfig:
    lot_size: int = 65
    strike_step: int = 50
    moneyness: str = "ATM"
    expiry_weekday: int = 1
    risk_free_rate: float = 0.065
    skip_0dte: bool = False
    expiry_weeks_ahead: int = 0


@dataclass(frozen=True)
class BacktestConfig:
    strategy: StrategyConfig = StrategyConfig()
    risk: RiskConfig = RiskConfig()
    option: OptionConfig = OptionConfig()
