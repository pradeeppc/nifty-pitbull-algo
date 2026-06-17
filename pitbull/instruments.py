"""Helpers to resolve tradable option contracts from the Groww instrument master.

Used by the paper trader to map a strategy signal ("buy an ATM weekly CALL")
to a concrete Groww trading symbol whose live LTP we can quote.
"""

from __future__ import annotations

from datetime import date

import pandas as pd


def nifty_options(instruments: pd.DataFrame, underlying: str = "NIFTY") -> pd.DataFrame:
    """Return the option rows for an underlying with numeric strike/expiry cols."""
    df = instruments.copy()
    mask = (
        (df["underlying_symbol"].astype(str).str.upper() == underlying)
        & (df["segment"] == "FNO")
        & (df["instrument_type"].isin(["CE", "PE"]))
    )
    opts = df[mask].copy()
    opts["strike"] = pd.to_numeric(opts["strike_price"], errors="coerce")
    opts["expiry"] = pd.to_datetime(opts["expiry_date"], errors="coerce")
    opts["lot"] = pd.to_numeric(opts["lot_size"], errors="coerce")
    return opts.dropna(subset=["strike", "expiry"])


def nearest_expiry(opts: pd.DataFrame, on_or_after: date, skip_same_day: bool = False) -> pd.Timestamp:
    """The nearest weekly expiry on or after a date (the current weekly contract).

    When ``skip_same_day`` is True, contracts expiring *today* are excluded so we
  avoid 0DTE (extreme theta on expiry day).
    """
    if skip_same_day:
        future = opts[opts["expiry"].dt.date > on_or_after]
    else:
        future = opts[opts["expiry"].dt.date >= on_or_after]
    if future.empty:
        raise ValueError("No option expiries found on or after the given date")
    return future["expiry"].min()


def find_atm_option(
    opts: pd.DataFrame,
    spot: float,
    option_type: str,
    on_or_after: date,
    strike_step: int = 50,
    moneyness: str = "ATM",
    skip_0dte: bool = False,
) -> pd.Series:
    """Pick the contract closest to spot (ATM) for the nearest expiry."""
    atm = round(spot / strike_step) * strike_step
    if moneyness.upper() == "ITM1":
        target = atm - strike_step if option_type == "CE" else atm + strike_step
    elif moneyness.upper() == "OTM1":
        target = atm + strike_step if option_type == "CE" else atm - strike_step
    else:
        target = atm

    expiry = nearest_expiry(opts, on_or_after, skip_same_day=skip_0dte)
    candidates = opts[(opts["instrument_type"] == option_type) & (opts["expiry"] == expiry)]
    if candidates.empty:
        raise ValueError(f"No {option_type} contracts for expiry {expiry.date()}")
    nearest = candidates.iloc[(candidates["strike"] - target).abs().argsort()]
    return nearest.iloc[0]


def nifty_nearest_future(
    instruments: pd.DataFrame,
    on_or_after: date,
    underlying: str = "NIFTY",
) -> pd.Series:
    """Return the front-month NIFTY futures row from the instrument master."""
    df = instruments.copy()
    mask = (
        (df["underlying_symbol"].astype(str).str.upper() == underlying)
        & (df["segment"] == "FNO")
        & (df["instrument_type"].astype(str).str.upper() == "FUT")
    )
    futs = df[mask].copy()
    futs["expiry"] = pd.to_datetime(futs["expiry_date"], errors="coerce")
    futs = futs.dropna(subset=["expiry"])
    future = futs[futs["expiry"].dt.date >= on_or_after]
    if future.empty:
        raise ValueError(f"No {underlying} futures found on or after {on_or_after}")
    expiry = future["expiry"].min()
    candidates = future[future["expiry"] == expiry]
    return candidates.iloc[0]


def extract_ltp(quote: dict) -> float | None:
    """Pull the last traded price from a Groww quote dict (shape-tolerant)."""
    if not isinstance(quote, dict):
        return None
    for key in ("last_price", "ltp", "close", "last_traded_price"):
        if key in quote and quote[key] is not None:
            return float(quote[key])
    # Some responses nest under a payload/data key.
    for nest in ("payload", "data"):
        if isinstance(quote.get(nest), dict):
            inner = extract_ltp(quote[nest])
            if inner is not None:
                return inner
    return None
