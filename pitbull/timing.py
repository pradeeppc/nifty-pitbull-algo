"""Session-time and expiry helpers (Indian market calendar conventions)."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pandas as pd

MARKET_CLOSE = time(15, 30)


def parse_hhmm(value: str) -> time:
    """Parse a ``"HH:MM"`` string into a ``datetime.time``."""
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def within_session(index: pd.DatetimeIndex, start: str, end: str) -> pd.Series:
    """Boolean mask: True for timestamps whose clock time is in [start, end]."""
    start_t = parse_hhmm(start)
    end_t = parse_hhmm(end)
    times = index.time
    mask = [(start_t <= t <= end_t) for t in times]
    return pd.Series(mask, index=index)


def within_entry_windows(
    index: pd.DatetimeIndex,
    windows: tuple[tuple[str, str], ...],
) -> pd.Series:
    """True when clock time falls in any of the ``(start, end)`` windows."""
    if not windows:
        return pd.Series(True, index=index)
    combined = pd.Series(False, index=index)
    for start, end in windows:
        combined |= within_session(index, start, end)
    return combined

def next_weekly_expiry(moment: datetime, expiry_weekday: int) -> datetime:
    """Return the next weekly-expiry datetime (at market close) on/after ``moment``.

    ``expiry_weekday`` follows ``datetime.weekday()`` (Mon=0 .. Sun=6). If today is
    the expiry weekday but the close has already passed, roll to next week.
    """
    days_ahead = (expiry_weekday - moment.weekday()) % 7
    candidate = (moment + timedelta(days=days_ahead)).replace(
        hour=MARKET_CLOSE.hour, minute=MARKET_CLOSE.minute, second=0, microsecond=0
    )
    if candidate < moment:
        candidate += timedelta(days=7)
    return candidate


def minutes_to_expiry(moment: datetime, expiry_weekday: int, weeks_ahead: int = 0) -> float:
    """Minutes from ``moment`` until the weekly expiry close (optionally next week)."""
    expiry = next_weekly_expiry(moment, expiry_weekday)
    if weeks_ahead > 0:
        expiry += timedelta(weeks=weeks_ahead)
    return (expiry - moment).total_seconds() / 60.0
