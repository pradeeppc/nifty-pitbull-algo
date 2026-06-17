"""Data access: Groww historical candles, local caching, CSV, and synthetic data.

Groww intraday history is limited (~3 months for 1/5-min candles), so we cache
every pull locally to avoid re-hitting the API and to keep backtests reproducible.
A synthetic generator is provided so the toolkit can be exercised end-to-end
*without* network/credentials (used by tests and the demo).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent.parent / "data_cache"

OHLC_COLUMNS = ["open", "high", "low", "close", "volume"]

# Map an interval in minutes to Groww's ``candle_interval`` string values.
INTERVAL_TO_GROWW = {
    1: "1minute",
    2: "2minute",
    3: "3minute",
    5: "5minute",
    10: "10minute",
    15: "15minute",
    30: "30minute",
    60: "1hour",
    240: "4hour",
    1440: "1day",
}


def _ensure_cache_dir() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce to a DatetimeIndex with lower-cased OHLCV columns, sorted ascending."""
    out = df.copy()
    out.columns = [str(c).lower() for c in out.columns]
    ts_col = next((c for c in ("timestamp", "time", "date", "datetime") if c in out.columns), None)
    if ts_col is not None:
        out[ts_col] = pd.to_datetime(out[ts_col])
        out = out.set_index(ts_col)
    out.index = pd.to_datetime(out.index)
    keep = [c for c in OHLC_COLUMNS + ["vix", "vwap"] if c in out.columns]
    out = out[keep].sort_index()
    return out


def load_csv(path: str | Path) -> pd.DataFrame:
    """Load OHLCV (and optional ``vix``) candles from a CSV file."""
    return _normalize(pd.read_csv(path))


def merge_vix(price_df: pd.DataFrame, vix_df: pd.DataFrame) -> pd.DataFrame:
    """Attach a ``vix`` column to ``price_df`` using the VIX close per bar.

    Uses a backward as-of join so each price bar takes the most recent VIX
    observation at or before its timestamp (robust to minor timestamp gaps).
    """
    left = price_df.sort_index()
    right = vix_df.sort_index()[["close"]].rename(columns={"close": "vix"})
    merged = pd.merge_asof(
        left,
        right,
        left_index=True,
        right_index=True,
        direction="backward",
    )
    return merged


def merge_futures_vwap(index_df: pd.DataFrame, futures_df: pd.DataFrame) -> pd.DataFrame:
    """Attach futures volume VWAP translated into index price space.

    Futures trade at a premium/discount to spot. Subtracting the per-bar basis
    (fut_close - index_close) maps the institutional VWAP onto the index series
    used for option signals.
    """
    from . import levels

    left = index_df.sort_index()
    fut = futures_df.sort_index()
    fut_vwap = levels.session_vwap(fut).rename("vwap")
    fut_close = fut["close"].rename("fut_close")
    right = pd.concat([fut_vwap, fut_close], axis=1)
    merged = pd.merge_asof(
        left,
        right,
        left_index=True,
        right_index=True,
        direction="backward",
    )
    basis = merged["fut_close"] - merged["close"]
    merged["vwap"] = merged["vwap"] - basis
    merged = merged.drop(columns=["fut_close"], errors="ignore")
    merged["vwap"] = merged["vwap"].ffill()
    if merged["vwap"].isna().any():
        proxy = levels.session_vwap(merged)
        merged["vwap"] = merged["vwap"].fillna(proxy)
    return merged


# --------------------------------------------------------------------- Groww
def _parse_groww_candles(payload) -> pd.DataFrame:
    """Parse the various shapes Groww's historical endpoint may return."""
    candles = payload.get("candles", payload) if isinstance(payload, dict) else payload
    if not candles:
        return pd.DataFrame(columns=["timestamp", *OHLC_COLUMNS])

    rows = []
    for c in candles:
        if isinstance(c, (list, tuple)):
            ts, o, h, low, close = c[0], c[1], c[2], c[3], c[4]
            vol = c[5] if len(c) > 5 else 0
        else:  # dict-shaped candle
            ts = c.get("timestamp") or c.get("time")
            o, h, low, close = c["open"], c["high"], c["low"], c["close"]
            vol = c.get("volume", 0)
        # Groww timestamps may be epoch seconds or ISO strings.
        ts = pd.to_datetime(ts, unit="s") if isinstance(ts, (int, float)) else pd.to_datetime(ts)
        rows.append({"timestamp": ts, "open": o, "high": h, "low": low, "close": close, "volume": vol})

    return pd.DataFrame(rows)


def fetch_groww_candles(
    client,
    groww_symbol: str,
    exchange: str,
    segment: str,
    start: datetime,
    end: datetime,
    interval_minutes: int = 5,
    use_cache: bool = True,
) -> pd.DataFrame:
    """Fetch historical candles from Groww with transparent local caching.

    ``client`` is an authenticated ``GrowwAPI`` instance and ``groww_symbol`` is
    the Groww symbol (e.g. ``"NSE-NIFTY"`` for the index). Results are cached as
    parquet keyed by the request parameters so repeated backtests stay offline.

    Note: this hits Groww's Market Data API, which requires that entitlement to be
    enabled on your account; otherwise the call raises an "Access forbidden" error.
    """
    candle_interval = INTERVAL_TO_GROWW.get(interval_minutes)
    if candle_interval is None:
        raise ValueError(f"Unsupported interval_minutes={interval_minutes}")

    _ensure_cache_dir()
    key = f"{groww_symbol}_{interval_minutes}_{start:%Y%m%d%H%M}_{end:%Y%m%d%H%M}"
    cache_file = CACHE_DIR / f"{hashlib.md5(key.encode()).hexdigest()}.pkl"

    if use_cache and cache_file.exists():
        return _normalize(pd.read_pickle(cache_file))

    payload = client.get_historical_candles(
        exchange=exchange,
        segment=segment,
        groww_symbol=groww_symbol,
        start_time=start.strftime("%Y-%m-%d %H:%M:%S"),
        end_time=end.strftime("%Y-%m-%d %H:%M:%S"),
        candle_interval=candle_interval,
    )
    df = _normalize(_parse_groww_candles(payload))
    if use_cache and not df.empty:
        df.to_pickle(cache_file)
    return df


# ----------------------------------------------------------------- synthetic
def generate_synthetic(
    days: int = 40,
    interval_minutes: int = 5,
    start_price: float = 22_000.0,
    seed: int = 7,
    vix: float = 13.0,
) -> pd.DataFrame:
    """Generate plausible intraday NIFTY candles for offline testing/demo.

    The series alternates trending and choppy days so the strategy's trend filter
    and anti-chop gate both get exercised. This is NOT market data -- it only
    validates that the machinery runs and behaves sensibly end-to-end.
    """
    rng = np.random.default_rng(seed)
    bars_per_day = int((6 * 60 + 15) / interval_minutes)  # ~09:15-15:30
    records = []
    price = start_price
    day = datetime(2024, 1, 1, 9, 15)

    d = 0
    while d < days:
        if day.weekday() >= 5:  # skip weekends
            day += timedelta(days=1)
            continue
        # Each day gets a random drift regime: trend up, trend down, or chop.
        regime = rng.choice([0.6, -0.6, 0.0], p=[0.35, 0.35, 0.30])
        vol = rng.uniform(2.0, 6.0)
        t = day.replace(hour=9, minute=15)
        for _ in range(bars_per_day):
            drift = regime + rng.normal(0, 1) * vol
            open_ = price
            close = max(open_ + drift, 1.0)
            high = max(open_, close) + abs(rng.normal(0, vol / 2))
            low = min(open_, close) - abs(rng.normal(0, vol / 2))
            records.append(
                {
                    "timestamp": t,
                    "open": round(open_, 2),
                    "high": round(high, 2),
                    "low": round(low, 2),
                    "close": round(close, 2),
                    "volume": int(abs(rng.normal(100000, 30000))),
                    "vix": round(vix + rng.normal(0, 1.0), 2),
                }
            )
            price = close
            t += timedelta(minutes=interval_minutes)
        day += timedelta(days=1)
        d += 1

    return _normalize(pd.DataFrame(records))
