"""Put-Call Ratio (PCR) from the live Groww option chain.

PCR = total Put open-interest / total Call open-interest. It is a contrarian
sentiment gauge: heavy put writing (high PCR) reflects a bullish floor, heavy
call writing (low PCR) reflects a bearish ceiling.

IMPORTANT: option-chain open interest has **no history** on Groww, so PCR can
only be computed live. It is therefore a paper-trading / live filter, not a
backtestable feature. The parsing function is kept pure (operates on a plain
dict) so it can be unit-tested without the network.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class PCRSnapshot:
    pcr: float
    call_oi: float
    put_oi: float
    n_strikes: int
    underlying_ltp: float | None


def compute_pcr(chain: dict, band: float | None = None) -> PCRSnapshot:
    """Compute PCR from a Groww ``get_option_chain`` response dict.

    ``band``: if given, only strikes within +/- ``band`` index points of the
    underlying LTP are counted (a near-the-money PCR, less skewed by deep,
    illiquid wings). When the band excludes every strike we fall back to the
    full chain rather than dividing by zero.
    """
    if not isinstance(chain, dict):
        raise TypeError("chain must be a dict from get_option_chain")
    strikes = chain.get("strikes") or {}
    spot = chain.get("underlying_ltp")

    def _accumulate(restrict: bool) -> tuple[float, float, int]:
        call_oi = put_oi = 0.0
        n = 0
        for strike_str, legs in strikes.items():
            if restrict and band is not None and spot is not None:
                try:
                    if abs(float(strike_str) - float(spot)) > band:
                        continue
                except (TypeError, ValueError):
                    continue
            ce = (legs or {}).get("CE") or {}
            pe = (legs or {}).get("PE") or {}
            call_oi += float(ce.get("open_interest") or 0.0)
            put_oi += float(pe.get("open_interest") or 0.0)
            n += 1
        return call_oi, put_oi, n

    call_oi, put_oi, n = _accumulate(restrict=True)
    if n == 0 or call_oi == 0:
        # Band too tight (or no calls in band): use the whole chain.
        call_oi, put_oi, n = _accumulate(restrict=False)

    pcr = (put_oi / call_oi) if call_oi > 0 else 0.0
    return PCRSnapshot(
        pcr=round(pcr, 4),
        call_oi=call_oi,
        put_oi=put_oi,
        n_strikes=n,
        underlying_ltp=float(spot) if spot is not None else None,
    )


def fetch_pcr(
    client,
    expiry: pd.Timestamp,
    underlying: str = "NIFTY",
    band: float | None = None,
) -> PCRSnapshot:
    """Fetch the live option chain for ``expiry`` and return its PCR snapshot."""
    exchange = getattr(client, "EXCHANGE_NSE", "NSE")
    chain = client.get_option_chain(
        exchange=exchange,
        underlying=underlying,
        expiry_date=pd.Timestamp(expiry).strftime("%Y-%m-%d"),
    )
    return compute_pcr(chain, band=band)
