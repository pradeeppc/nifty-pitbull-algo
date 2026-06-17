import numpy as np
import pandas as pd
import pytest

from pitbull import indicators


@pytest.fixture
def ohlc():
    rng = np.random.default_rng(0)
    close = pd.Series(100 + np.cumsum(rng.normal(0, 1, 200)))
    high = close + rng.uniform(0.1, 1.0, 200)
    low = close - rng.uniform(0.1, 1.0, 200)
    return high, low, close


def test_ema_matches_manual_first_value():
    s = pd.Series([1.0, 2.0, 3.0, 4.0])
    out = indicators.ema(s, 2)
    # ewm(adjust=False) seeds with the first observation.
    assert out.iloc[0] == pytest.approx(1.0)
    assert out.iloc[-1] > out.iloc[0]


def test_ema_rejects_nonpositive_period():
    with pytest.raises(ValueError):
        indicators.ema(pd.Series([1.0, 2.0]), 0)


def test_atr_is_positive(ohlc):
    high, low, close = ohlc
    atr = indicators.atr(high, low, close, 14)
    assert (atr.dropna() > 0).all()


def test_adx_within_bounds(ohlc):
    high, low, close = ohlc
    out = indicators.adx(high, low, close, 14)
    assert set(out.columns) == {"adx", "plus_di", "minus_di"}
    adx = out["adx"].dropna()
    assert ((adx >= 0) & (adx <= 100)).all()
