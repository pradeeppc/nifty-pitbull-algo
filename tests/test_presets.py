"""Preset wiring smoke tests."""

from pitbull.presets import default_config, resolve_preset, risk_inr_for_capital


def test_default_config_values():
    cfg = default_config(100_000.0)
    assert cfg.strategy.entry_windows == (("09:30", "11:00"),)
    assert cfg.strategy.use_gap_filter
    assert cfg.strategy.use_futures_vwap
    assert cfg.risk.hard_target_r == 2.0
    assert cfg.risk.expiry_day_size_frac == 0.5


def test_risk_inr_scales_with_capital():
    assert risk_inr_for_capital(200_000.0) == 16_000.0


def test_resolve_preset_returns_default():
    assert resolve_preset("live_prep").strategy.entry_windows == default_config().strategy.entry_windows
