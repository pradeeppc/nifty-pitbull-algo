"""Event-driven backtester for the Pit Bull intraday option-buying strategy.

The loop walks the NIFTY index candles one bar at a time (no look-ahead):

  1. advance the risk manager (resets daily limits on day rollover)
  2. if a position is open, manage it (trail, partial book, stop, target, square-off)
  3. else, if a fresh signal fires and risk allows, open an ATM option position

Option premiums are modelled with Black-Scholes (see ``option_pricing``); the
underlying index path drives delta/gamma gains while time decay is applied via
the shrinking time-to-expiry. The "uncle point" stop is defined on the underlying
(an ATR multiple), exactly as a discretionary trader would place it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

import pandas as pd

from .config import BacktestConfig
from .exits import expiry_time_exit_due
from .sizing import expiry_day_size_scale
from .option_pricing import black_scholes, minutes_to_years
from .risk import RiskManager
from .signals import SIGNAL_CALL, SIGNAL_NONE, SIGNAL_PUT, generate_signals
from .stops import stop_spot_for_entry
from .timing import minutes_to_expiry, parse_hhmm


@dataclass
class Position:
    direction: str          # "CE" or "PE"
    strike: float
    entry_time: pd.Timestamp
    entry_spot: float
    entry_premium: float
    iv: float
    lot_size: int
    total_lots: int
    remaining_lots: int
    stop_spot: float
    risk_points: float
    favorable_extreme: float
    realized_pnl: float = 0.0
    partial_done: bool = False

    @property
    def is_call(self) -> bool:
        return self.direction == SIGNAL_CALL


@dataclass
class BacktestResult:
    trades: pd.DataFrame
    equity_curve: pd.DataFrame
    config: BacktestConfig
    final_equity: float = field(init=False)

    def __post_init__(self):
        self.final_equity = (
            float(self.equity_curve["equity"].iloc[-1])
            if not self.equity_curve.empty
            else self.config.risk.initial_capital
        )


class Backtester:
    def __init__(self, cfg: BacktestConfig | None = None):
        self.cfg = cfg or BacktestConfig()
        self.risk = RiskManager(self.cfg.risk)
        self._square_off: time = parse_hhmm(self.cfg.strategy.square_off)

    # ------------------------------------------------------------------ pricing
    def _iv_for(self, vix_value: float | None) -> float:
        s = self.cfg.strategy
        if s.use_vix_for_iv and vix_value is not None and vix_value > 0:
            return float(vix_value) / 100.0
        return s.default_iv

    def _premium(self, spot: float, strike: float, when: pd.Timestamp, iv: float, opt: str) -> float:
        t_years = minutes_to_years(
            minutes_to_expiry(
                when.to_pydatetime(),
                self.cfg.option.expiry_weekday,
                self.cfg.option.expiry_weeks_ahead,
            )
        )
        quote = black_scholes(spot, strike, t_years, iv, opt, self.cfg.option.risk_free_rate)
        return max(quote.price, 0.0)

    def _atm_strike(self, spot: float, direction: str) -> float:
        step = self.cfg.option.strike_step
        atm = round(spot / step) * step
        moneyness = self.cfg.option.moneyness.upper()
        if moneyness == "ATM":
            return atm
        # Shift one step toward in-/out-of-the-money relative to the direction.
        if direction == SIGNAL_CALL:
            return atm - step if moneyness == "ITM1" else atm + step
        return atm + step if moneyness == "ITM1" else atm - step

    # -------------------------------------------------------------- open / close
    def _try_open(self, direction: str, row: pd.Series, ts: pd.Timestamp) -> Position | None:
        if self.cfg.option.skip_0dte and ts.weekday() == self.cfg.option.expiry_weekday:
            return None
        spot = float(row["close"])
        atr = float(row["atr"])
        if not atr > 0:
            return None

        strike = self._atm_strike(spot, direction)
        iv = self._iv_for(row.get("vix"))
        entry_premium = self._premium(spot, strike, ts, iv, direction)
        if entry_premium <= 0:
            return None

        stop_mult = self.cfg.risk.atr_stop_mult
        stop_spot = stop_spot_for_entry(direction, row, self.cfg.risk)
        stop_premium = self._premium(stop_spot, strike, ts, iv, direction)

        size_scale = expiry_day_size_scale(ts, self.cfg)
        sizing = self.risk.size_position(
            entry_premium, stop_premium, self.cfg.option.lot_size, size_scale=size_scale,
        )
        if sizing.lots <= 0:
            return None

        return Position(
            direction=direction,
            strike=strike,
            entry_time=ts,
            entry_spot=spot,
            entry_premium=entry_premium,
            iv=iv,
            lot_size=self.cfg.option.lot_size,
            total_lots=sizing.lots,
            remaining_lots=sizing.lots,
            stop_spot=stop_spot,
            risk_points=abs(spot - stop_spot),
            favorable_extreme=spot,
        )

    def _leg_pnl(self, pos: Position, exit_premium: float, lots: int) -> float:
        qty = lots * pos.lot_size
        return (exit_premium - pos.entry_premium) * qty

    def _finalize(self, pos: Position, exit_premium: float, ts: pd.Timestamp, reason: str) -> dict:
        gross = pos.realized_pnl + self._leg_pnl(pos, exit_premium, pos.remaining_lots)
        total_qty = pos.total_lots * pos.lot_size
        cost = self.cfg.risk.cost_per_trade_pct / 100.0 * pos.entry_premium * total_qty
        net = gross - cost
        self.risk.record_trade(net)
        return {
            "entry_time": pos.entry_time,
            "exit_time": ts,
            "direction": pos.direction,
            "strike": pos.strike,
            "entry_spot": pos.entry_spot,
            "exit_spot": None,  # filled by caller (knows the exit spot)
            "entry_premium": pos.entry_premium,
            "exit_premium": exit_premium,
            "lots": pos.total_lots,
            "iv": pos.iv,
            "gross_pnl": gross,
            "cost": cost,
            "pnl": net,
            "exit_reason": reason,
        }

    # ------------------------------------------------------------------- manage
    def _manage(self, pos: Position, row: pd.Series, ts: pd.Timestamp) -> dict | None:
        high, low, close, atr = float(row["high"]), float(row["low"]), float(row["close"]), float(row["atr"])
        iv = self._iv_for(row.get("vix"))
        s = self.cfg.risk

        # 1) trail the stop using the favorable extreme (chandelier-style).
        if s.use_trailing:
            if pos.is_call:
                pos.favorable_extreme = max(pos.favorable_extreme, high)
                trail = pos.favorable_extreme - s.trail_atr_mult * atr
                pos.stop_spot = max(pos.stop_spot, trail)
            else:
                pos.favorable_extreme = min(pos.favorable_extreme, low)
                trail = pos.favorable_extreme + s.trail_atr_mult * atr
                pos.stop_spot = min(pos.stop_spot, trail)

        # 2) hard square-off at session end.
        if ts.time() >= self._square_off:
            exit_prem = self._premium(close, pos.strike, ts, iv, pos.direction)
            rec = self._finalize(pos, exit_prem, ts, "square_off")
            rec["exit_spot"] = close
            return rec

        partial_target = (
            pos.entry_spot + s.partial_book_r * pos.risk_points
            if pos.is_call
            else pos.entry_spot - s.partial_book_r * pos.risk_points
        )
        hard_target = (
            pos.entry_spot + s.hard_target_r * pos.risk_points
            if pos.is_call
            else pos.entry_spot - s.hard_target_r * pos.risk_points
        )

        stop_hit = low <= pos.stop_spot if pos.is_call else high >= pos.stop_spot
        if ts <= pos.entry_time:
            stop_hit = False  # signal-candle H/L already touched intrabar before close fill
        target_hit = high >= hard_target if pos.is_call else low <= hard_target
        partial_hit = (high >= partial_target) if pos.is_call else (low <= partial_target)

        # 3) Conservative ordering: assume the stop fills before the target when
        # both are touched in the same bar (worst case for an option buyer).
        if stop_hit:
            exit_prem = self._premium(pos.stop_spot, pos.strike, ts, iv, pos.direction)
            rec = self._finalize(pos, exit_prem, ts, "stop")
            rec["exit_spot"] = pos.stop_spot
            return rec

        exit_prem_close = self._premium(close, pos.strike, ts, iv, pos.direction)
        if expiry_time_exit_due(ts, pos.entry_time, pos.entry_premium, exit_prem_close, self.cfg):
            rec = self._finalize(pos, exit_prem_close, ts, "expiry_time")
            rec["exit_spot"] = close
            return rec

        # R-multiple exits (1R partial book, 2R hard target).
        if s.use_partial_book and partial_hit and not pos.partial_done and pos.total_lots > 1:
            partial_lots = max(1, int(round(pos.total_lots * s.partial_book_frac)))
            partial_lots = min(partial_lots, pos.remaining_lots - 1)
            if partial_lots >= 1:
                exit_prem = self._premium(partial_target, pos.strike, ts, iv, pos.direction)
                pos.realized_pnl += self._leg_pnl(pos, exit_prem, partial_lots)
                pos.remaining_lots -= partial_lots
                pos.partial_done = True
                pos.stop_spot = pos.entry_spot

        if s.use_hard_target and target_hit:
            exit_prem = self._premium(hard_target, pos.strike, ts, iv, pos.direction)
            rec = self._finalize(pos, exit_prem, ts, "target")
            rec["exit_spot"] = hard_target
            return rec

        return None

    # --------------------------------------------------------------------- run
    def run(self, df: pd.DataFrame) -> BacktestResult:
        """Run the backtest over a NIFTY index OHLC(+vix) DataFrame."""
        data = generate_signals(df, self.cfg.strategy)
        position: Position | None = None
        trades: list[dict] = []
        equity_points: list[dict] = []

        for ts, row in data.iterrows():
            self.risk.on_bar(ts)
            exited_this_bar = False

            if position is not None:
                record = self._manage(position, row, ts)
                if record is not None:
                    trades.append(record)
                    position = None
                    exited_this_bar = True

            if position is None and not exited_this_bar:
                signal = row["signal"]
                if signal in (SIGNAL_CALL, SIGNAL_PUT):
                    allowed, _reason = self.risk.can_open()
                    if allowed:
                        position = self._try_open(signal, row, ts)

            equity_points.append({"timestamp": ts, "equity": self.risk.equity})

        # Close any still-open position at the final bar's close.
        if position is not None:
            last_ts = data.index[-1]
            last_row = data.iloc[-1]
            iv = self._iv_for(last_row.get("vix"))
            exit_prem = self._premium(float(last_row["close"]), position.strike, last_ts, iv, position.direction)
            rec = self._finalize(position, exit_prem, last_ts, "eod_forced")
            rec["exit_spot"] = float(last_row["close"])
            trades.append(rec)
            equity_points[-1]["equity"] = self.risk.equity

        trades_df = pd.DataFrame(trades)
        equity_df = pd.DataFrame(equity_points).set_index("timestamp")
        return BacktestResult(trades=trades_df, equity_curve=equity_df, config=self.cfg)
