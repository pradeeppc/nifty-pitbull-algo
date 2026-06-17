import pandas as pd

from pitbull.config import StrategyConfig
from pitbull.data_loader import generate_synthetic
from pitbull.signals import SIGNAL_CALL, SIGNAL_NONE, SIGNAL_PUT, generate_signals


def test_signals_have_expected_values():
    df = generate_synthetic(days=20, interval_minutes=5, seed=3)
    out = generate_signals(df, StrategyConfig())
    assert "signal" in out.columns
    assert set(out["signal"].unique()).issubset({SIGNAL_CALL, SIGNAL_PUT, SIGNAL_NONE})


def test_no_signal_outside_session_window():
    df = generate_synthetic(days=10, interval_minutes=5, seed=1)
    windows = (("10:00", "11:00"),)
    out = generate_signals(df, StrategyConfig(entry_windows=windows))
    fired = out[out["signal"] != SIGNAL_NONE]
    for ts in fired.index:
        t = ts.time()
        assert pd.Timestamp("10:00").time() <= t <= pd.Timestamp("11:00").time()


def test_high_vix_blocks_entries():
    df = generate_synthetic(days=15, seed=2)
    df["vix"] = 99.0
    out = generate_signals(df, StrategyConfig(max_vix=30.0))
    assert (out["signal"] == SIGNAL_NONE).all()


def test_adx_max_blocks_exhausted_trend():
    df = generate_synthetic(days=15, seed=5)
    out = generate_signals(df, StrategyConfig(adx_threshold=0, adx_max=55.0))
    fired = out[out["signal"] != SIGNAL_NONE]
    assert (fired["adx"] <= 55.0).all()


def test_pullback_blocks_entry_after_waterfall_bar():
    idx = pd.date_range("2024-06-03 09:15", periods=6, freq="5min")
    df = pd.DataFrame(
        {
            "open": [100, 101, 102, 103, 102, 100],
            "high": [101, 102, 103, 104, 103, 100.5],
            "low": [99.5, 100.5, 101.5, 102.5, 98, 99.5],
            "close": [101, 102, 103, 103.5, 99, 100.2],
            "volume": [1000] * 6,
        },
        index=idx,
    )
    cfg = StrategyConfig(
        pullback_tol_atr=2.0,
        pullback_waterfall_atr=0.8,
        adx_threshold=0,
        entry_windows=(("09:15", "15:30"),),
    )
    out = generate_signals(df, cfg)
    assert out["signal"].iloc[-1] != SIGNAL_CALL


def test_pullback_rising_adx_filter():
    idx = pd.date_range("2024-06-03 09:15", periods=12, freq="5min")
    close = [100, 101, 102, 103, 104, 105, 104.5, 104, 103.8, 104.2, 104.5, 105]
    df = pd.DataFrame(
        {
            "open": close,
            "high": [c + 0.5 for c in close],
            "low": [c - 0.5 for c in close],
            "close": close,
            "volume": [1000] * 12,
        },
        index=idx,
    )
    loose = StrategyConfig(
        pullback_tol_atr=2.0,
        adx_threshold=0,
        pullback_waterfall_atr=99,
        pullback_require_rising_adx=False,
        entry_windows=(("09:15", "15:30"),),
    )
    strict = StrategyConfig(
        pullback_tol_atr=2.0,
        adx_threshold=0,
        pullback_waterfall_atr=99,
        pullback_require_rising_adx=True,
        entry_windows=(("09:15", "15:30"),),
    )
    n_loose = (generate_signals(df, loose)["signal"] != SIGNAL_NONE).sum()
    n_strict = (generate_signals(df, strict)["signal"] != SIGNAL_NONE).sum()
    assert n_strict <= n_loose
