"""Black-Scholes option pricing used to approximate option premium P&L.

Why this exists
---------------
Groww (and most retail feeds) only expose a few months of intraday option-premium
history, and only for contracts that currently exist. To backtest an *option
buying* strategy over a meaningful sample we therefore model the premium from the
underlying index path with Black-Scholes, using India VIX as the implied-vol
proxy. This captures the two forces that matter to a buyer: directional delta/gamma
gains and theta decay.

This is an approximation. Real fills differ because of the vol smile, bid/ask
spreads, and IV changes. Treat backtest results as directional, not exact, and
always forward-test on paper before risking capital.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from scipy.stats import norm

YEAR_MINUTES = 365.0 * 24.0 * 60.0


@dataclass(frozen=True)
class OptionQuote:
    price: float
    delta: float
    theta_per_day: float


def _d1_d2(spot: float, strike: float, t_years: float, iv: float, r: float):
    if t_years <= 0 or iv <= 0:
        return None, None
    vol_sqrt_t = iv * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (r + 0.5 * iv * iv) * t_years) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    return d1, d2


def black_scholes(
    spot: float,
    strike: float,
    t_years: float,
    iv: float,
    option_type: str,
    r: float = 0.065,
) -> OptionQuote:
    """Price a European option and return price, delta, and per-day theta.

    At/!past expiry (``t_years <= 0``) the option collapses to intrinsic value.
    """
    is_call = option_type.upper() in ("CE", "C", "CALL")

    if t_years <= 0 or iv <= 0:
        intrinsic = max(spot - strike, 0.0) if is_call else max(strike - spot, 0.0)
        delta = (1.0 if spot > strike else 0.0) if is_call else (-1.0 if spot < strike else 0.0)
        return OptionQuote(price=intrinsic, delta=delta, theta_per_day=0.0)

    d1, d2 = _d1_d2(spot, strike, t_years, iv, r)
    discount = math.exp(-r * t_years)
    pdf_d1 = norm.pdf(d1)

    if is_call:
        price = spot * norm.cdf(d1) - strike * discount * norm.cdf(d2)
        delta = norm.cdf(d1)
        theta_year = (
            -(spot * pdf_d1 * iv) / (2 * math.sqrt(t_years))
            - r * strike * discount * norm.cdf(d2)
        )
    else:
        price = strike * discount * norm.cdf(-d2) - spot * norm.cdf(-d1)
        delta = norm.cdf(d1) - 1.0
        theta_year = (
            -(spot * pdf_d1 * iv) / (2 * math.sqrt(t_years))
            + r * strike * discount * norm.cdf(-d2)
        )

    return OptionQuote(price=price, delta=delta, theta_per_day=theta_year / 365.0)


def minutes_to_years(minutes: float) -> float:
    """Convert a horizon in minutes to years (Black-Scholes time units)."""
    return max(minutes, 0.0) / YEAR_MINUTES
