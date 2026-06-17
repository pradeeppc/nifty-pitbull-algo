"""Track PCR/writer-blocked signals and resolve hypothetical index outcomes."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import BacktestConfig
from .exits import index_r_levels, index_partial_hit, index_stop_hit, index_target_hit
from .stops import stop_spot_for_entry


@dataclass
class ShadowSignal:
    signal_time: str
    direction: str
    entry_spot: float
    stop_spot: float
    partial_target: float
    hard_target: float
    block_reason: str
    initial_risk_points: float = 0.0
    partial_done: bool = False
    status: str = "open"
    exit_time: str = ""
    exit_spot: float = 0.0
    index_r_result: float = 0.0  # +R if won directionally at 2R, -1R at stop, etc.


@dataclass
class ShadowTracker:
    """Log blocked entries and resolve index-level would-have outcomes."""

    cfg: BacktestConfig
    log_file: Path
    open_signals: list[ShadowSignal] = field(default_factory=list)

    def record_block(
        self,
        direction: str,
        row: pd.Series,
        ts: pd.Timestamp,
        reason: str,
    ) -> None:
        spot = float(row["close"])
        stop = stop_spot_for_entry(direction, row, self.cfg.risk)
        _, partial, hard = index_r_levels(spot, stop, direction, self.cfg)
        sig = ShadowSignal(
            signal_time=str(ts),
            direction=direction,
            entry_spot=spot,
            stop_spot=stop,
            partial_target=partial,
            hard_target=hard,
            block_reason=reason,
            initial_risk_points=abs(spot - stop),
        )
        self.open_signals.append(sig)
        self._append(sig, event="blocked")
        self._write_summary()

    def update_bar(self, row: pd.Series, ts: pd.Timestamp) -> None:
        if not self.open_signals:
            return
        high, low, close = float(row["high"]), float(row["low"]), float(row["close"])
        still_open: list[ShadowSignal] = []
        for sig in self.open_signals:
            if sig.status != "open":
                still_open.append(sig)
                continue
            entry_ts = pd.Timestamp(sig.signal_time)
            stop = index_stop_hit(sig.direction, high, low, sig.stop_spot) and ts > entry_ts
            if stop:
                self._close(sig, ts, close, "stop", -1.0)
                continue
            if (
                not sig.partial_done
                and index_partial_hit(sig.direction, high, low, sig.partial_target)
            ):
                sig.partial_done = True
                sig.stop_spot = sig.entry_spot
                self._append(sig, event="partial")
                still_open.append(sig)
                continue
            if index_target_hit(sig.direction, high, low, sig.hard_target):
                r = 1.0 if sig.partial_done else 2.0
                self._close(sig, ts, close, "target", r)
                continue
            if ts.time() >= datetime.strptime(self.cfg.strategy.square_off, "%H:%M").time():
                move = close - sig.entry_spot
                if sig.direction == "PE":
                    move = -move
                denom = sig.initial_risk_points if sig.initial_risk_points > 0 else 1.0
                r = round(move / denom, 2)
                self._close(sig, ts, close, "square_off", r)
                continue
            still_open.append(sig)
        self.open_signals = still_open
        self._write_summary()

    def _close(self, sig: ShadowSignal, ts: pd.Timestamp, spot: float, status: str, r: float) -> None:
        sig.status = status
        sig.exit_time = str(ts)
        sig.exit_spot = spot
        sig.index_r_result = r
        self._append(sig, event="closed")

    def _append(self, sig: ShadowSignal, event: str) -> None:
        record = {**asdict(sig), "event": event, "logged_at": datetime.now().isoformat(timespec="seconds")}
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        header = not self.log_file.exists()
        pd.DataFrame([record]).to_csv(self.log_file, mode="a", header=header, index=False)

    def _write_summary(self) -> None:
        if not self.log_file.exists():
            return
        df = pd.read_csv(self.log_file)
        closed = df[df["event"] == "closed"]
        summary = {
            "updated": datetime.now().isoformat(timespec="seconds"),
            "blocked_total": int((df["event"] == "blocked").sum()),
            "closed_total": len(closed),
            "open_total": int((df["event"] == "blocked").sum() - len(closed)),
            "avg_r_when_closed": round(float(closed["index_r_result"].mean()), 2) if len(closed) else None,
            "win_rate_closed": round(100.0 * (closed["index_r_result"] > 0).mean(), 1) if len(closed) else None,
        }
        summary_path = self.log_file.with_name("signal_shadow_summary.json")
        summary_path.write_text(json.dumps(summary, indent=2))
