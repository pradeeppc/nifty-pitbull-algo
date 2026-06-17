"""One-line daily session summary for paper forward-testing."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd


@dataclass(frozen=True)
class SessionSummary:
    session_date: str
    trades_today: int
    max_trades: int
    day_pnl: float
    daily_dd_pct: float
    median_realized_multiple: float | None
    pcr_blocked_today: int
    pcr_blocked_total: int
    fill_exits_total: int
    readiness_verdict: str
    readiness_label: str

    def one_liner(self) -> str:
        pnl_sign = "+" if self.day_pnl >= 0 else ""
        mult = (
            f"{self.median_realized_multiple:.2f}"
            if self.median_realized_multiple is not None
            else "—"
        )
        return (
            f"{self.session_date} | Trades: {self.trades_today}/{self.max_trades} | "
            f"PnL: {pnl_sign}₹{self.day_pnl:,.0f} | Daily DD: {self.daily_dd_pct:.1f}% | "
            f"Realized Mult (med): {mult} | PCR blocked: {self.pcr_blocked_today} | "
            f"Readiness: {self.readiness_label}"
        )


def _load_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


def fill_quality_verdict(median: float | None, n_exits: int, min_trades: int = 20) -> str:
    if n_exits < min_trades or median is None:
        return "insufficient_data"
    if median >= 0.85:
        return "go_live_confident"
    if median >= 0.70:
        return "go_live_cautious"
    if median >= 0.50:
        return "half_size_only"
    return "do_not_go_live"


def readiness_label(verdict: str, min_trades: int = 20, n_exits: int = 0) -> str:
    if verdict == "go_live_confident":
        return "GO (100% size)"
    if verdict == "go_live_cautious":
        return "GO (70% size)"
    if verdict == "half_size_only":
        return "GO (50% size)"
    if verdict == "do_not_go_live":
        return "STOP"
    remaining = max(0, min_trades - n_exits)
    return f"BUILD ({remaining} more exits)"


def _date_series(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_datetime(df[col], errors="coerce").dt.date


def build_session_summary(
    reports_dir: Path,
    *,
    session_date: date | None = None,
    day_pnl: float | None = None,
    trades_today: int | None = None,
    day_start_equity: float | None = None,
    max_trades: int = 3,
    min_trades: int = 20,
) -> SessionSummary:
    """Build summary from logs; optional live risk-manager fields override today's slice."""
    reports_dir = Path(reports_dir)
    today = session_date or date.today()
    today_str = today.isoformat()

    trades_df = _load_csv(reports_dir / "paper_trades.csv")
    fill_df = _load_csv(reports_dir / "fill_quality.csv")
    shadow_df = _load_csv(reports_dir / "signal_shadow.csv")

    if trades_today is None and not trades_df.empty and "exit_time" in trades_df.columns:
        exits_today = trades_df[_date_series(trades_df, "exit_time") == today]
        trades_today = len(exits_today)
    trades_today = trades_today or 0

    if day_pnl is None and not trades_df.empty and "exit_time" in trades_df.columns:
        exits_today = trades_df[_date_series(trades_df, "exit_time") == today]
        day_pnl = float(exits_today["pnl"].sum()) if not exits_today.empty else 0.0
    day_pnl = day_pnl if day_pnl is not None else 0.0

    if day_start_equity is None and not trades_df.empty and "equity" in trades_df.columns:
        prior = trades_df[_date_series(trades_df, "exit_time") < today]
        if not prior.empty:
            day_start_equity = float(prior["equity"].iloc[-1])
        elif not trades_df.empty:
            first = trades_df.iloc[0]
            day_start_equity = float(first["equity"]) - float(first.get("pnl", 0))
    if day_start_equity is None or day_start_equity <= 0:
        day_start_equity = 100_000.0

    daily_dd_pct = 100.0 * abs(min(0.0, day_pnl)) / day_start_equity

    closed = fill_df[fill_df["leg"] == "full"] if "leg" in fill_df.columns else fill_df
    mults = closed["realized_multiple"].dropna() if "realized_multiple" in closed.columns else pd.Series(dtype=float)
    median_mult = float(mults.median()) if len(mults) else None
    n_fill = len(closed)

    verdict = fill_quality_verdict(median_mult, n_fill, min_trades)
    label = readiness_label(verdict, min_trades, n_fill)

    pcr_today = 0
    pcr_total = 0
    if not shadow_df.empty and "event" in shadow_df.columns:
        blocked = shadow_df[shadow_df["event"] == "blocked"]
        pcr_total = len(blocked)
        time_col = "logged_at" if "logged_at" in blocked.columns else "signal_time"
        if time_col in blocked.columns:
            pcr_today = int((_date_series(blocked, time_col) == today).sum())

    return SessionSummary(
        session_date=today_str,
        trades_today=trades_today,
        max_trades=max_trades,
        day_pnl=round(day_pnl, 2),
        daily_dd_pct=round(daily_dd_pct, 1),
        median_realized_multiple=round(median_mult, 3) if median_mult is not None else None,
        pcr_blocked_today=pcr_today,
        pcr_blocked_total=pcr_total,
        fill_exits_total=n_fill,
        readiness_verdict=verdict,
        readiness_label=label,
    )


def print_and_log_summary(
    reports_dir: Path,
    *,
    day_pnl: float | None = None,
    trades_today: int | None = None,
    day_start_equity: float | None = None,
    max_trades: int = 3,
    min_trades: int = 20,
    log: bool = True,
) -> str:
    """Print one-line summary, append to daily_summary.log, update latest JSON."""
    summary = build_session_summary(
        reports_dir,
        day_pnl=day_pnl,
        trades_today=trades_today,
        day_start_equity=day_start_equity,
        max_trades=max_trades,
        min_trades=min_trades,
    )
    line = summary.one_liner()
    print(line)
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    if log:
        log_path = reports_dir / "daily_summary.log"
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        latest = reports_dir / "daily_summary_latest.json"
        latest.write_text(
            json.dumps(
                {
                    "updated": datetime.now().isoformat(timespec="seconds"),
                    "line": line,
                    "summary": summary.__dict__,
                },
                indent=2,
            )
        )
    return line
