from dataclasses import replace

import pandas as pd

from pitbull.config import BacktestConfig
from pitbull.sizing import expiry_day_size_scale


def test_expiry_full_size_before_cutoff():
    cfg = replace(
        BacktestConfig(),
        risk=replace(
            BacktestConfig().risk,
            expiry_day_size_frac=0.5,
            expiry_day_full_size_until="10:30",
        ),
    )
    early = pd.Timestamp("2026-06-16 09:45:00")  # Tuesday
    late = pd.Timestamp("2026-06-16 11:00:00")
    assert expiry_day_size_scale(early, cfg) == 1.0
    assert expiry_day_size_scale(late, cfg) == 0.5


def test_non_expiry_day_full_size():
    ts = pd.Timestamp("2026-06-15 11:00:00")  # Monday
    assert expiry_day_size_scale(ts, BacktestConfig()) == 1.0
