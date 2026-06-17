"""Performance metrics and human-readable reporting for backtest results."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .backtest import BacktestResult


def compute_metrics(result: BacktestResult) -> dict:
    """Summarize a backtest into a flat dict of headline statistics."""
    trades = result.trades
    initial = result.config.risk.initial_capital

    if trades.empty:
        return {
            "trades": 0,
            "win_rate_pct": 0.0,
            "total_pnl": 0.0,
            "return_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy": 0.0,
            "avg_win": 0.0,
            "avg_loss": 0.0,
            "max_drawdown_pct": 0.0,
            "final_equity": initial,
        }

    pnl = trades["pnl"]
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]

    gross_profit = wins.sum()
    gross_loss = abs(losses.sum())
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else np.inf

    equity = result.equity_curve["equity"]
    running_max = equity.cummax()
    drawdown = (equity - running_max) / running_max
    max_dd = abs(drawdown.min()) * 100 if not drawdown.empty else 0.0

    total_pnl = pnl.sum()

    return {
        "trades": int(len(trades)),
        "win_rate_pct": round(100.0 * len(wins) / len(trades), 2),
        "total_pnl": round(float(total_pnl), 2),
        "return_pct": round(100.0 * total_pnl / initial, 2),
        "profit_factor": round(float(profit_factor), 2),
        "expectancy": round(float(pnl.mean()), 2),
        "avg_win": round(float(wins.mean()) if len(wins) else 0.0, 2),
        "avg_loss": round(float(losses.mean()) if len(losses) else 0.0, 2),
        "max_drawdown_pct": round(float(max_dd), 2),
        "final_equity": round(float(result.final_equity), 2),
    }


def summarize_trades(trades: pd.DataFrame) -> dict:
    """Compute headline stats from a (subset of) trades DataFrame.

    Useful for slicing results by period or option type without re-running the
    backtest, e.g. train/test splits and CE-vs-PE diagnostics.
    """
    if trades.empty:
        return {"trades": 0, "win_rate_pct": 0.0, "total_pnl": 0.0,
                "profit_factor": 0.0, "expectancy": 0.0}
    pnl = trades["pnl"]
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    gross_loss = abs(losses.sum())
    pf = wins.sum() / gross_loss if gross_loss > 0 else float("inf")
    return {
        "trades": int(len(trades)),
        "win_rate_pct": round(100.0 * len(wins) / len(trades), 2),
        "total_pnl": round(float(pnl.sum()), 2),
        "profit_factor": round(float(pf), 2),
        "expectancy": round(float(pnl.mean()), 2),
    }


def exit_reason_breakdown(result: BacktestResult) -> pd.DataFrame:
    """Per-exit-reason counts and net P&L (diagnoses *why* trades end)."""
    if result.trades.empty:
        return pd.DataFrame(columns=["count", "pnl"])
    grouped = result.trades.groupby("exit_reason")["pnl"]
    return pd.DataFrame({"count": grouped.size(), "pnl": grouped.sum().round(2)})


def format_report(result: BacktestResult) -> str:
    """Render a compact text report suitable for the console."""
    m = compute_metrics(result)
    lines = [
        "=" * 46,
        "  PIT BULL BACKTEST REPORT",
        "=" * 46,
        f"  Trades            : {m['trades']}",
        f"  Win rate          : {m['win_rate_pct']} %",
        f"  Total P&L         : Rs {m['total_pnl']:,}",
        f"  Return on capital : {m['return_pct']} %",
        f"  Profit factor     : {m['profit_factor']}",
        f"  Expectancy/trade  : Rs {m['expectancy']:,}",
        f"  Avg win           : Rs {m['avg_win']:,}",
        f"  Avg loss          : Rs {m['avg_loss']:,}",
        f"  Max drawdown      : {m['max_drawdown_pct']} %",
        f"  Final equity      : Rs {m['final_equity']:,}",
        "=" * 46,
    ]
    breakdown = exit_reason_breakdown(result)
    if not breakdown.empty:
        lines.append("  Exit reasons:")
        for reason, brow in breakdown.iterrows():
            lines.append(f"    {reason:<14}: {int(brow['count'])} trades, Rs {brow['pnl']:,}")
        lines.append("=" * 46)
    return "\n".join(lines)
