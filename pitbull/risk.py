"""Money management: position sizing, the "uncle point", and circuit breakers.

Schwartz repeatedly said money management mattered more than any single idea.
This module is the enforcement layer:

  * fixed-fractional risk per trade (the pre-defined "uncle point")
  * a hard cap on premium outlay per trade
  * daily loss limit, daily profit lock-in, max trades/day
  * a losing-streak cooldown to stop revenge trading
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .config import RiskConfig


@dataclass
class SizingResult:
    lots: int
    risk_amount: float
    premium_outlay: float
    reason: str = ""


class RiskManager:
    """Stateful guard rails, advanced bar-by-bar through the backtest."""

    def __init__(self, cfg: RiskConfig):
        self.cfg = cfg
        self.equity = cfg.initial_capital
        self._day = None
        self._day_start_equity = cfg.initial_capital
        self._day_trades = 0
        self._day_pnl = 0.0
        self._loss_streak = 0
        self._halted_today = False

    def start_day(self, date) -> None:
        self._day = date
        self._day_start_equity = self.equity
        self._day_trades = 0
        self._day_pnl = 0.0
        self._loss_streak = 0
        self._halted_today = False

    def on_bar(self, timestamp) -> None:
        """Detect day rollovers so daily limits reset automatically."""
        date = timestamp.date()
        if date != self._day:
            self.start_day(date)

    def can_open(self) -> tuple[bool, str]:
        """Whether a new position may be opened right now, with a reason if not."""
        if self._halted_today:
            return False, "halted_for_day"
        if self._day_trades >= self.cfg.max_trades_per_day:
            return False, "max_trades_per_day"

        if self.cfg.daily_loss_limit_pct > 0:
            loss_limit = -abs(self.cfg.daily_loss_limit_pct / 100.0 * self._day_start_equity)
            if self._day_pnl <= loss_limit:
                self._halted_today = True
                return False, "daily_loss_limit"

        if self.cfg.daily_profit_lock_pct > 0:
            profit_lock = self.cfg.daily_profit_lock_pct / 100.0 * self._day_start_equity
            if self._day_pnl >= profit_lock:
                self._halted_today = True
                return False, "daily_profit_lock"

        if self.cfg.loss_streak_cooldown > 0 and self._loss_streak >= self.cfg.loss_streak_cooldown:
            return False, "loss_streak_cooldown"

        return True, ""

    def size_position(
        self,
        entry_premium: float,
        stop_premium: float,
        lot_size: int,
        size_scale: float = 1.0,
    ) -> SizingResult:
        """Compute lots so a stop-out loses ~``risk_per_trade_inr`` or ``risk_per_trade_pct``."""
        per_unit_risk = max(entry_premium - stop_premium, 1e-6)
        scale = max(0.0, min(float(size_scale), 1.0))
        if self.cfg.risk_per_trade_inr > 0:
            risk_amount = self.cfg.risk_per_trade_inr * scale
        else:
            risk_amount = self.cfg.risk_per_trade_pct / 100.0 * self.equity * scale
        risk_per_lot = per_unit_risk * lot_size
        lots_by_risk = math.floor(risk_amount / risk_per_lot) if risk_per_lot > 0 else 0

        # Cap premium outlay per trade.
        max_deploy = self.cfg.max_deploy_pct / 100.0 * self.equity
        cost_per_lot = entry_premium * lot_size
        lots_by_capital = math.floor(max_deploy / cost_per_lot) if cost_per_lot > 0 else 0

        lots = max(min(lots_by_risk, lots_by_capital), 0)
        if self.cfg.max_lots > 0:
            lots = min(lots, self.cfg.max_lots)
        reason = "" if lots > 0 else "size_zero"
        return SizingResult(
            lots=lots,
            risk_amount=risk_amount,
            premium_outlay=lots * cost_per_lot,
            reason=reason,
        )

    def record_trade(self, pnl: float) -> None:
        """Update equity and daily counters after a closed trade."""
        self.equity += pnl
        self._day_pnl += pnl
        self._day_trades += 1
        if pnl < 0:
            self._loss_streak += 1
        else:
            self._loss_streak = 0

    @property
    def day_pnl(self) -> float:
        return self._day_pnl
