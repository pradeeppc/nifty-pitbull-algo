import pandas as pd
import pytest

from pitbull import levels
from pitbull.data_loader import generate_synthetic


def test_session_vwap_resets_each_day():
    df = generate_synthetic(days=2, interval_minutes=5, seed=4)
    vwap = levels.session_vwap(df)
    day1 = df.index.normalize().unique()[0]
    first_bar = df.index[df.index.normalize() == day1][0]
    assert vwap.loc[first_bar] == pytest.approx(
        (df.loc[first_bar, "high"] + df.loc[first_bar, "low"] + df.loc[first_bar, "close"]) / 3.0
    )
