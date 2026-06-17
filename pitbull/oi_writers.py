"""Call/Put writer analysis from the live Groww option chain.

Open interest (OI) approximates outstanding *written* contracts. We use it to
gauge where institutions are positioned:

* **Put writers** (high put OI) → support / bullish undertone → favours **CE** buys
* **Call writers** (high call OI) → resistance / bearish ceiling → favours **PE** buys

Like PCR, this is **live-only** (no historical OI on Groww for backtests).
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import StrategyConfig
from .pcr import PCRSnapshot, compute_pcr


@dataclass(frozen=True)
class WriterSnapshot:
    """Near-money OI snapshot with ATM strike and writer walls."""

    pcr: float
    call_oi: float
    put_oi: float
    n_strikes: int
    spot: float | None
    atm_strike: float | None
    atm_call_oi: float
    atm_put_oi: float
    max_call_strike: float | None
    max_call_oi: float
    max_put_strike: float | None
    max_put_oi: float

    @property
    def atm_put_call_ratio(self) -> float:
        if self.atm_call_oi <= 0:
            return 0.0
        return self.atm_put_oi / self.atm_call_oi

    @property
    def atm_call_put_ratio(self) -> float:
        if self.atm_put_oi <= 0:
            return 0.0
        return self.atm_call_oi / self.atm_put_oi


def _strike_rows(chain: dict, band: float | None) -> list[tuple[float, float, float]]:
    strikes = chain.get("strikes") or {}
    spot = chain.get("underlying_ltp")
    rows: list[tuple[float, float, float]] = []
    for strike_str, legs in strikes.items():
        try:
            strike = float(strike_str)
        except (TypeError, ValueError):
            continue
        if band is not None and spot is not None:
            try:
                if abs(strike - float(spot)) > band:
                    continue
            except (TypeError, ValueError):
                continue
        ce = (legs or {}).get("CE") or {}
        pe = (legs or {}).get("PE") or {}
        rows.append((
            strike,
            float(ce.get("open_interest") or 0.0),
            float(pe.get("open_interest") or 0.0),
        ))
    return rows


def strike_oi_dataframe(chain: dict, band: float | None = 500.0) -> pd.DataFrame:
    """Per-strike call/put OI for bar charts (sorted by strike)."""
    rows = _strike_rows(chain, band)
    if not rows and band is not None:
        rows = _strike_rows(chain, band=None)
    if not rows:
        return pd.DataFrame(columns=["strike", "call_oi", "put_oi"])
    return (
        pd.DataFrame(rows, columns=["strike", "call_oi", "put_oi"])
        .sort_values("strike")
        .reset_index(drop=True)
    )


def compute_writer_snapshot(chain: dict, band: float | None = 500.0) -> WriterSnapshot:
    """Build a writer snapshot from a Groww ``get_option_chain`` response."""
    if not isinstance(chain, dict):
        raise TypeError("chain must be a dict from get_option_chain")

    pcr_snap = compute_pcr(chain, band=band)
    spot = pcr_snap.underlying_ltp
    rows = _strike_rows(chain, band)
    if not rows and band is not None:
        rows = _strike_rows(chain, band=None)
        pcr_snap = compute_pcr(chain, band=None)

    atm_strike: float | None = None
    atm_ce = atm_pe = 0.0
    max_call_strike: float | None = None
    max_call_oi = 0.0
    max_put_strike: float | None = None
    max_put_oi = 0.0

    if rows:
        if spot is not None:
            atm_row = min(rows, key=lambda r: abs(r[0] - float(spot)))
            atm_strike, atm_ce, atm_pe = atm_row
        else:
            atm_strike, atm_ce, atm_pe = rows[0]

        mc = max(rows, key=lambda r: r[1])
        max_call_strike, max_call_oi = mc[0], mc[1]
        mp = max(rows, key=lambda r: r[2])
        max_put_strike, max_put_oi = mp[0], mp[2]

    return WriterSnapshot(
        pcr=pcr_snap.pcr,
        call_oi=pcr_snap.call_oi,
        put_oi=pcr_snap.put_oi,
        n_strikes=pcr_snap.n_strikes,
        spot=spot,
        atm_strike=atm_strike,
        atm_call_oi=atm_ce,
        atm_put_oi=atm_pe,
        max_call_strike=max_call_strike,
        max_call_oi=max_call_oi,
        max_put_strike=max_put_strike,
        max_put_oi=max_put_oi,
    )


def fetch_writer_snapshot(
    client,
    expiry: pd.Timestamp,
    underlying: str = "NIFTY",
    band: float | None = 500.0,
) -> WriterSnapshot:
    exchange = getattr(client, "EXCHANGE_NSE", "NSE")
    chain = client.get_option_chain(
        exchange=exchange,
        underlying=underlying,
        expiry_date=pd.Timestamp(expiry).strftime("%Y-%m-%d"),
    )
    return compute_writer_snapshot(chain, band=band)


def writer_in_dead_zone(snap: WriterSnapshot, cfg: StrategyConfig) -> bool:
    if not (cfg.use_pcr_filter or cfg.use_oi_writer_filter):
        return False
    return cfg.pcr_bear_max < snap.pcr < cfg.pcr_bull_min


def _blocked_by_call_wall(snap: WriterSnapshot, cfg: StrategyConfig) -> bool:
    if not cfg.writer_block_call_wall or snap.spot is None or snap.max_call_strike is None:
        return False
    spot = float(snap.spot)
    if snap.max_call_strike <= spot:
        return False
    if snap.max_call_strike - spot > cfg.writer_wall_pts:
        return False
    if snap.max_put_oi <= 0:
        return snap.max_call_oi > 0
    return snap.max_call_oi >= snap.max_put_oi * cfg.writer_wall_oi_ratio


def _blocked_by_put_wall(snap: WriterSnapshot, cfg: StrategyConfig) -> bool:
    if not cfg.writer_block_put_wall or snap.spot is None or snap.max_put_strike is None:
        return False
    spot = float(snap.spot)
    if snap.max_put_strike >= spot:
        return False
    if spot - snap.max_put_strike > cfg.writer_wall_pts:
        return False
    if snap.max_call_oi <= 0:
        return snap.max_put_oi > 0
    return snap.max_put_oi >= snap.max_call_oi * cfg.writer_wall_oi_ratio


def writer_allows_direction(snap: WriterSnapshot, direction: str, cfg: StrategyConfig) -> bool:
    """Return whether call/put writer positioning supports buying ``direction``."""
    if not (cfg.use_pcr_filter or cfg.use_oi_writer_filter):
        return True
    if writer_in_dead_zone(snap, cfg):
        return False

    if direction == "CE":
        if snap.pcr < cfg.pcr_bull_min:
            return False
        if cfg.use_oi_writer_filter:
            if snap.atm_put_call_ratio < cfg.writer_atm_put_min_ratio:
                return False
            if _blocked_by_call_wall(snap, cfg):
                return False
        return True

    if direction == "PE":
        if snap.pcr > cfg.pcr_bear_max:
            return False
        if cfg.use_oi_writer_filter:
            if snap.atm_call_put_ratio < cfg.writer_atm_call_min_ratio:
                return False
            if _blocked_by_put_wall(snap, cfg):
                return False
        return True

    return False
