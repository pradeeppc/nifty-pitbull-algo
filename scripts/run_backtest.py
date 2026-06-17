"""Run a Pit Bull backtest from CSV, synthetic data, or a saved parquet cache.

Examples
--------
Offline smoke test (no credentials needed)::

    python -m scripts.run_backtest --synthetic

From a CSV of NIFTY index candles (columns: timestamp,open,high,low,close[,vix])::

    python -m scripts.run_backtest --csv data/nifty_5min.csv

Tune knobs::

    python -m scripts.run_backtest --synthetic --risk-per-trade 10 --adx 22
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dataclasses import replace

from pitbull.backtest import Backtester  # noqa: E402
from pitbull.data_loader import generate_synthetic, load_csv  # noqa: E402
from pitbull.metrics import format_report  # noqa: E402
from pitbull.presets import default_config, risk_inr_for_capital  # noqa: E402


def build_config(args: argparse.Namespace):
    cfg = default_config(args.capital)
    risk_inr = (
        args.risk_inr
        if args.risk_inr is not None
        else risk_inr_for_capital(args.capital)
    )
    strat_kw: dict = {"interval_minutes": args.interval}
    if args.adx is not None:
        strat_kw["adx_threshold"] = args.adx
    return replace(
        cfg,
        strategy=replace(cfg.strategy, **strat_kw),
        risk=replace(
            cfg.risk,
            initial_capital=args.capital,
            risk_per_trade_inr=risk_inr,
            risk_per_trade_pct=0.0 if risk_inr > 0 else args.risk_per_trade,
            atr_stop_mult=args.atr_stop,
        ),
    )


def load_data(args: argparse.Namespace):
    if args.synthetic:
        return generate_synthetic(days=args.days, interval_minutes=args.interval)
    if args.csv:
        return load_csv(args.csv)
    raise SystemExit("Provide --synthetic or --csv <path>.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Pit Bull intraday options backtest")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--synthetic", action="store_true", help="use generated demo data")
    source.add_argument("--csv", type=str, help="path to NIFTY index OHLC CSV")

    parser.add_argument("--days", type=int, default=60, help="synthetic days to generate")
    parser.add_argument("--interval", type=int, default=5, help="candle interval (minutes)")
    parser.add_argument("--capital", type=float, default=100_000.0)
    parser.add_argument(
        "--risk-inr",
        type=float,
        default=None,
        help="fixed Rs risk per trade (default: Rs8k per Rs1L capital)",
    )
    parser.add_argument("--risk-per-trade", type=float, default=8.0, help="%% equity risked when --risk-inr 0")
    parser.add_argument("--atr-stop", type=float, default=1.5, help="ATR multiple for stop")
    parser.add_argument(
        "--adx",
        type=float,
        default=None,
        help="ADX trend-strength gate (default: 40)",
    )
    parser.add_argument("--save-trades", type=str, default="", help="optional CSV path for trades")
    args = parser.parse_args()

    data = load_data(args)
    cfg = build_config(args)
    result = Backtester(cfg).run(data)

    print(format_report(result))

    if args.save_trades and not result.trades.empty:
        out = Path(args.save_trades)
        out.parent.mkdir(parents=True, exist_ok=True)
        result.trades.to_csv(out, index=False)
        print(f"\nTrades written to {out}")


if __name__ == "__main__":
    main()
