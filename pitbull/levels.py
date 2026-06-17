"""Session VWAP for intraday pullback entries.

Caveat: the NIFTY *index* feed carries no volume, so :func:`session_vwap` falls
back to an anchored average-price proxy when volume is absent. Feed futures
candles (which have volume) for a true VWAP.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _session_key(index: pd.DatetimeIndex) -> pd.Series:
    return pd.Series(index.normalize(), index=index)


def session_vwap(df: pd.DataFrame) -> pd.Series:
    """Intraday VWAP anchored to each session open.

    Uses volume if available; otherwise returns the cumulative mean of the
    typical price (an anchored average-price proxy) so it still works on the
    volume-less index feed.
    """
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    day = _session_key(df.index)
    volume = pd.to_numeric(df["volume"], errors="coerce") if "volume" in df.columns else None

    if volume is not None and volume.fillna(0).abs().sum() > 0:
        vol = volume.fillna(0)
        pv = (typical * vol).groupby(day).cumsum()
        cv = vol.groupby(day).cumsum().replace(0, np.nan)
        return (pv / cv).rename("vwap")

    grouped = typical.groupby(day)
    proxy = grouped.cumsum() / (grouped.cumcount() + 1)
    return proxy.rename("vwap")
