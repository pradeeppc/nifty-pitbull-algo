"""Intraday option-buying signals: EMA trend + VWAP pullback."""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators, levels
from .config import StrategyConfig
from .timing import parse_hhmm, within_entry_windows

REQUIRED_COLUMNS = ("open", "high", "low", "close")

SIGNAL_CALL = "CE"
SIGNAL_PUT = "PE"
SIGNAL_NONE = ""


def _validate(df: pd.DataFrame) -> None:
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"DataFrame missing required columns: {missing}")
    if not isinstance(df.index, pd.DatetimeIndex):
        raise TypeError("DataFrame must be indexed by a DatetimeIndex")


def add_indicators(df: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
    """Attach indicator columns used by the strategy (non-mutating)."""
    _validate(df)
    out = df.copy()

    out["trend_ema"] = indicators.ema(out["close"], cfg.trend_ema)
    out["atr"] = indicators.atr(out["high"], out["low"], out["close"], cfg.atr_period)
    adx_df = indicators.adx(out["high"], out["low"], out["close"], cfg.adx_period)
    out["adx"] = adx_df["adx"]

    if cfg.use_futures_vwap and "vwap" in df.columns:
        out["vwap"] = df["vwap"].reindex(out.index)
    else:
        out["vwap"] = levels.session_vwap(out)

    return out


def _resume_volume_ok(out: pd.DataFrame, cfg: StrategyConfig, mask: pd.Series) -> pd.Series:
    if not cfg.pullback_require_resume_volume or "volume" not in out.columns:
        return pd.Series(True, index=out.index)
    vol = pd.to_numeric(out["volume"], errors="coerce").fillna(0)
    if vol.sum() <= 0:
        return pd.Series(True, index=out.index)
    lb = max(2, cfg.pullback_volume_lookback)
    avg = vol.rolling(lb, min_periods=lb).mean().shift(1)
    threshold = cfg.pullback_min_volume_ratio * avg
    return (~mask) | (vol >= threshold)


def _prior_day_close(out: pd.DataFrame) -> pd.Series:
    daily = out.groupby(out.index.date)["close"].last()
    dates = pd.Series(out.index.date, index=out.index)
    return dates.map(daily.shift(1))


def _gap_ok(out: pd.DataFrame, cfg: StrategyConfig) -> tuple[pd.Series, pd.Series]:
    """Return (ce_allowed, pe_allowed) gap-day masks."""
    if not cfg.use_gap_filter:
        allow = pd.Series(True, index=out.index)
        return allow, allow
    prior = _prior_day_close(out)
    day_open = out.groupby(out.index.date)["open"].transform("first")
    gap_pct = (day_open - prior).abs() / prior.replace(0, np.nan)
    is_gap = gap_pct >= cfg.gap_pct_threshold
    ce_ok = pe_ok = pd.Series(True, index=out.index)
    if cfg.gap_mode == "pause":
        session_open = parse_hhmm(cfg.session_open_time)
        for day, g in out.groupby(out.index.date):
            if not is_gap.loc[g.index].any():
                continue
            day_start = pd.Timestamp.combine(day, session_open)
            pause_end = day_start + pd.Timedelta(minutes=cfg.gap_pause_minutes)
            blocked = (g.index >= day_start) & (g.index < pause_end)
            ce_ok.loc[g.index[blocked]] = False
            pe_ok.loc[g.index[blocked]] = False
    elif cfg.gap_mode == "direction_only":
        gap_up = is_gap & (day_open > prior)
        gap_down = is_gap & (day_open < prior)
        ce_ok &= ~gap_down
        pe_ok &= ~gap_up
    return ce_ok, pe_ok


def _resumption_quality(out: pd.DataFrame, cfg: StrategyConfig) -> tuple[pd.Series, pd.Series]:
    if not cfg.use_resumption_quality:
        allow = pd.Series(True, index=out.index)
        return allow, allow
    bar_range = out["high"] - out["low"]
    body_up = out["close"] - out["open"]
    body_down = out["open"] - out["close"]
    range_ok = bar_range >= cfg.resumption_min_range_atr * out["atr"]
    ce_body = (body_up > 0) & (body_up >= cfg.resumption_min_body_frac * bar_range)
    pe_body = (body_down > 0) & (body_down >= cfg.resumption_min_body_frac * bar_range)
    ce_close = out["close"] >= out["high"] - (1.0 - cfg.resumption_min_close_frac) * bar_range
    pe_close = out["close"] <= out["low"] + (1.0 - cfg.resumption_min_close_frac) * bar_range
    return range_ok & ce_body & ce_close, range_ok & pe_body & pe_close


def _expiry_entry_ok(out: pd.DataFrame, cfg: StrategyConfig) -> pd.Series:
    if not cfg.expiry_day_entry_cutoff:
        return pd.Series(True, index=out.index)
    cutoff = parse_hhmm(cfg.expiry_day_entry_cutoff)
    is_expiry = pd.Series([ts.weekday() == cfg.expiry_weekday for ts in out.index], index=out.index)
    after_cutoff = pd.Series([ts.time() >= cutoff for ts in out.index], index=out.index)
    return ~(is_expiry & after_cutoff)


def generate_signals(df: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
    """Return ``df`` with indicator columns and a ``signal`` column."""
    out = add_indicators(df, cfg)

    trend_up = out["close"] > out["trend_ema"]
    trend_down = out["close"] < out["trend_ema"]
    trending = out["adx"] > cfg.adx_threshold
    if cfg.adx_max > 0:
        trending &= out["adx"] <= cfg.adx_max

    in_window = within_entry_windows(out.index, cfg.entry_windows).to_numpy()
    expiry_ok = _expiry_entry_ok(out, cfg).to_numpy()
    gap_ce, gap_pe = _gap_ok(out, cfg)
    resume_ce, resume_pe = _resumption_quality(out, cfg)

    vol_ok = pd.Series(True, index=out.index)
    if "vix" in out.columns:
        vol_ok &= out["vix"] <= cfg.max_vix

    tol_mult = pd.Series(1.0, index=out.index)
    is_expiry = pd.Series([ts.weekday() == cfg.expiry_weekday for ts in out.index], index=out.index)
    if cfg.expiry_day_pullback_tol_mult != 1.0:
        tol_mult = tol_mult.where(~is_expiry, cfg.expiry_day_pullback_tol_mult)
    tol = cfg.pullback_tol_atr * tol_mult * out["atr"]
    near_vwap_up = (out["low"] <= out["vwap"] + tol) & (out["close"] > out["vwap"])
    near_vwap_down = (out["high"] >= out["vwap"] - tol) & (out["close"] < out["vwap"])
    resume_up = out["close"] > out["open"]
    resume_down = out["close"] < out["open"]
    trigger_up = near_vwap_up & resume_up
    trigger_down = near_vwap_down & resume_down

    trigger_up &= _resume_volume_ok(out, cfg, trigger_up)
    trigger_down &= _resume_volume_ok(out, cfg, trigger_down)
    trigger_up &= resume_ce
    trigger_down &= resume_pe

    long_ok = trend_up & trending & trigger_up & vol_ok & in_window & expiry_ok & gap_ce
    short_ok = trend_down & trending & trigger_down & vol_ok & in_window & expiry_ok & gap_pe

    prior_range = (out["high"] - out["low"]).shift(1)
    prior_red = (out["close"] - out["open"]).shift(1) < 0
    prior_green = (out["close"] - out["open"]).shift(1) > 0
    waterfall = prior_range > cfg.pullback_waterfall_atr * out["atr"]
    ce_quality = ~(waterfall & prior_red)
    pe_quality = ~(waterfall & prior_green)

    if cfg.pullback_require_rising_adx:
        n = max(1, cfg.pullback_adx_rise_bars)
        rising_adx = out["adx"] > out["adx"].shift(n)
        ce_quality &= rising_adx.fillna(False)
        pe_quality &= rising_adx.fillna(False)

    long_ok &= ce_quality
    short_ok &= pe_quality

    signal = pd.Series(SIGNAL_NONE, index=out.index, dtype=object)
    signal[long_ok] = SIGNAL_CALL
    signal[short_ok] = SIGNAL_PUT
    signal[long_ok & short_ok] = SIGNAL_NONE
    out["signal"] = signal
    return out
