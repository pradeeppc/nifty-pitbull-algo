import pytest

from pitbull.option_pricing import black_scholes, minutes_to_years


def test_call_price_increases_with_spot():
    cheap = black_scholes(22000, 22000, 7 / 365, 0.13, "CE").price
    rich = black_scholes(22100, 22000, 7 / 365, 0.13, "CE").price
    assert rich > cheap


def test_put_price_increases_as_spot_falls():
    base = black_scholes(22000, 22000, 7 / 365, 0.13, "PE").price
    lower = black_scholes(21900, 22000, 7 / 365, 0.13, "PE").price
    assert lower > base


def test_put_call_parity():
    spot, strike, t, iv, r = 22000, 22000, 30 / 365, 0.15, 0.065
    call = black_scholes(spot, strike, t, iv, "CE", r).price
    put = black_scholes(spot, strike, t, iv, "PE", r).price
    # C - P = S - K*e^{-rT}
    import math

    expected = spot - strike * math.exp(-r * t)
    assert (call - put) == pytest.approx(expected, abs=1e-6)


def test_expired_option_is_intrinsic():
    assert black_scholes(22050, 22000, 0, 0.13, "CE").price == pytest.approx(50.0)
    assert black_scholes(21950, 22000, 0, 0.13, "PE").price == pytest.approx(50.0)
    assert black_scholes(21950, 22000, 0, 0.13, "CE").price == pytest.approx(0.0)


def test_long_option_theta_is_negative():
    # A long option loses value as time passes, all else equal.
    q = black_scholes(22000, 22000, 7 / 365, 0.13, "CE")
    assert q.theta_per_day < 0


def test_call_delta_bounds():
    q = black_scholes(22000, 22000, 7 / 365, 0.13, "CE")
    assert 0.0 <= q.delta <= 1.0


def test_minutes_to_years_monotonic():
    assert minutes_to_years(0) == 0
    assert minutes_to_years(525600) == pytest.approx(1.0, rel=1e-3)
