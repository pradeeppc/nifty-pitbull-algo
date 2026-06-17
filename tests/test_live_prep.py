import pandas as pd

from pitbull.config import StrategyConfig
from pitbull.fill_quality import compute_fill_quality, realized_multiple
from pitbull.signals import SIGNAL_CALL, generate_signals


def test_realized_multiple_ratio():
    fq = compute_fill_quality(
        direction=SIGNAL_CALL,
        entry_spot=100.0,
        exit_spot=115.0,
        risk_points=10.0,
        entry_premium=50.0,
        exit_premium=57.5,
        initial_stop_premium=40.0,
    )
    assert fq.index_r == 1.5
    assert fq.premium_r == 0.75
    assert fq.realized_multiple == 0.5


def test_realized_multiple_near_zero_index_r():
    assert realized_multiple(0.02, 0.5) is None


def test_gap_direction_only_runs():
    idx = pd.date_range("2024-06-04 09:15", periods=20, freq="5min")
    rows = []
    for i, ts in enumerate(idx):
        if ts.date().day == 4 and i < 10:
            o, c = 100 - i * 0.1, 100 - i * 0.1
        elif ts.date().day == 4:
            o, c = 99.0, 99.2
        else:
            o, c = 100.0, 100.5
        rows.append({"open": o, "high": max(o, c) + 0.5, "low": min(o, c) - 0.5, "close": c})
    df = pd.DataFrame(rows, index=idx)
    cfg = StrategyConfig(
        use_gap_filter=True,
        gap_pct_threshold=0.005,
        gap_mode="direction_only",
        adx_threshold=0,
        pullback_tol_atr=5.0,
        entry_windows=(("09:15", "15:30"),),
    )
    out = generate_signals(df, cfg)
    assert "signal" in out.columns


def test_resumption_quality_filters_doji():
    idx = pd.date_range("2024-06-03 09:15", periods=30, freq="5min")
    close = [100 + (i % 5) * 0.2 for i in range(30)]
    df = pd.DataFrame(
        {
            "open": close,
            "high": [c + 0.1 for c in close],
            "low": [c - 0.1 for c in close],
            "close": close,
            "volume": [1000] * 30,
        },
        index=idx,
    )
    cfg = StrategyConfig(
        use_resumption_quality=True,
        resumption_min_range_atr=0.5,
        adx_threshold=0,
        pullback_tol_atr=5.0,
        entry_windows=(("09:15", "15:30"),),
    )
    out = generate_signals(df, cfg)
    assert (out["signal"] == "CE").sum() == 0
