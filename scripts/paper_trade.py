"""Run the live paper-trading engine (no real orders are placed).

During market hours::

    python -m scripts.paper_trade

Validate plumbing any time (one bar, no loop)::

    python -m scripts.paper_trade --once

Check live option-quote wiring for the current ATM contracts::

    python -m scripts.paper_trade --check
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pitbull import instruments as instr  # noqa: E402
from pitbull.auth import get_client  # noqa: E402
from pitbull.paper_trader import PaperTrader, REPORTS  # noqa: E402
from pitbull.presets import default_config  # noqa: E402
from pitbull.session_summary import print_and_log_summary  # noqa: E402


def check_quotes(trader: PaperTrader) -> None:
    """Resolve the current ATM CE/PE and print their live LTPs (smoke test)."""
    df = trader._fetch_candles()
    if df.empty:
        print("No candle data; cannot determine spot.")
        return
    spot = float(df["close"].iloc[-1])
    print(f"Latest NIFTY ~ {spot:.1f}")
    for opt_type in ("CE", "PE"):
        contract = instr.find_atm_option(
            trader._instr(), spot, opt_type, date.today(),
            trader.cfg.option.strike_step, trader.cfg.option.moneyness,
        )
        symbol = contract["trading_symbol"]
        ltp = trader._option_ltp(symbol)
        print(f"  {opt_type}: {symbol} (strike {contract['strike']:.0f}, "
              f"expiry {contract['expiry'].date()}) -> LTP {ltp}")


def _load_equity(trades_file: Path, default: float) -> float:
    """Resume paper equity from the last recorded trade, if any."""
    if not trades_file.exists():
        return default
    try:
        import pandas as pd

        t = pd.read_csv(trades_file)
        if not t.empty and "equity" in t.columns:
            return float(t["equity"].iloc[-1])
    except Exception:
        pass
    return default


def main() -> None:
    parser = argparse.ArgumentParser(description="Pit Bull paper trader")
    parser.add_argument("--once", action="store_true", help="run a single bar and exit")
    parser.add_argument("--check", action="store_true", help="print live ATM option quotes and exit")
    parser.add_argument(
        "--summary",
        action="store_true",
        help="print one-line daily summary from logs and exit",
    )
    parser.add_argument("--capital", type=float, default=100_000.0)
    parser.add_argument("--pcr", action="store_true", help="enable PCR sentiment filter (live OI)")
    parser.add_argument(
        "--writers",
        action="store_true",
        help="enable full call/put writer gate (ATM OI + walls; implies --pcr)",
    )
    args = parser.parse_args()

    if args.summary:
        print_and_log_summary(REPORTS)
        return

    use_pcr = args.pcr or args.writers
    base = default_config(args.capital)
    cfg = replace(
        base,
        strategy=replace(
            base.strategy,
            use_pcr_filter=use_pcr,
            use_oi_writer_filter=args.writers,
        ),
    )

    client = get_client()
    trader = PaperTrader(client, cfg, make_client=get_client)
    trader.risk.equity = _load_equity(REPORTS / "paper_trades.csv", args.capital)

    if args.check:
        check_quotes(trader)
    elif args.once:
        trader.step()
    else:
        trader.run()


if __name__ == "__main__":
    main()
