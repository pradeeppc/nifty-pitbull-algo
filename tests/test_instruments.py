from datetime import date

import pandas as pd
import pytest

from pitbull import instruments as instr


@pytest.fixture
def opts():
    return pd.DataFrame(
        {
            "trading_symbol": ["N23600CE", "N23650CE", "N23550CE", "N23600PE"],
            "instrument_type": ["CE", "CE", "CE", "PE"],
            "strike": [23600.0, 23650.0, 23550.0, 23600.0],
            "expiry": pd.to_datetime(["2026-06-16", "2026-06-16", "2026-06-16", "2026-06-16"]),
        }
    )


def test_find_atm_option_picks_nearest_strike(opts):
    row = instr.find_atm_option(opts, spot=23618, option_type="CE", on_or_after=date(2026, 6, 14))
    assert row["trading_symbol"] == "N23600CE"


def test_find_atm_option_itm_shifts_one_step(opts):
    # ITM call = one step below ATM (23600 - 50 = 23550).
    row = instr.find_atm_option(
        opts, spot=23618, option_type="CE", on_or_after=date(2026, 6, 14), moneyness="ITM1"
    )
    assert row["strike"] == 23550.0


def test_nearest_expiry(opts):
    assert instr.nearest_expiry(opts, date(2026, 6, 14)) == pd.Timestamp("2026-06-16")


def test_nearest_expiry_raises_when_all_past(opts):
    with pytest.raises(ValueError):
        instr.nearest_expiry(opts, date(2026, 7, 1))


def test_nearest_expiry_skip_same_day_uses_next_week():
    opts = pd.DataFrame(
        {
            "instrument_type": ["CE", "CE"],
            "strike": [24000.0, 24000.0],
            "expiry": pd.to_datetime(["2026-06-16", "2026-06-23"]),
        }
    )
    assert instr.nearest_expiry(opts, date(2026, 6, 16), skip_same_day=True) == pd.Timestamp(
        "2026-06-23"
    )


@pytest.mark.parametrize(
    "quote,expected",
    [
        ({"last_price": 100.0}, 100.0),
        ({"ltp": 55.5}, 55.5),
        ({"data": {"ltp": 42.0}}, 42.0),
        ({"payload": {"last_traded_price": 7.0}}, 7.0),
        ({}, None),
        ("not-a-dict", None),
    ],
)
def test_extract_ltp(quote, expected):
    assert instr.extract_ltp(quote) == expected
