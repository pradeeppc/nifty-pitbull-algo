"""Analyze NIFTY index vs futures basis stability for VWAP adjustment."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pitbull.auth import get_client  # noqa: E402
from pitbull.data_loader import fetch_groww_candles  # noqa: E402
from pitbull.instruments import nifty_nearest_future  # noqa: E402

from datetime import datetime, timedelta


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30, help="max 30 for 5-min candles on Groww")
    args = parser.parse_args()

    client = get_client()
    end = datetime.now()
    start = end - timedelta(days=args.days)
    nse = getattr(client, "EXCHANGE_NSE", "NSE")
    cash = getattr(client, "SEGMENT_CASH", "CASH")
    fno = getattr(client, "SEGMENT_FNO", "FNO")

    idx = fetch_groww_candles(client, "NSE-NIFTY", nse, cash, start, end, 5)
    fut_row = nifty_nearest_future(client.get_all_instruments(), end.date())
    fut_sym = str(fut_row.get("groww_symbol") or fut_row.get("trading_symbol"))
    fut = fetch_groww_candles(client, fut_sym, nse, fno, start, end, 5)

    merged = idx[["close"]].join(fut[["close"]].rename(columns={"close": "fut_close"}), how="inner")
    merged["basis"] = merged["fut_close"] - merged["close"]
    merged["basis_pct"] = 100.0 * merged["basis"] / merged["close"]

    daily = merged.groupby(merged.index.date)["basis"].agg(["mean", "std", "min", "max"])
    print(f"Futures: {fut_sym}")
    print(f"Bars aligned: {len(merged)}")
    print("\nOverall basis (fut - index):")
    print(f"  mean   : {merged['basis'].mean():.2f} pts ({merged['basis_pct'].mean():.3f}%)")
    print(f"  std    : {merged['basis'].std():.2f} pts")
    print(f"  min/max: {merged['basis'].min():.2f} / {merged['basis'].max():.2f}")
    print("\nIntraday basis std (avg per day):", round(daily["std"].mean(), 2), "pts")
    print("Daily basis range (avg max-min):", round((daily["max"] - daily["min"]).mean(), 2), "pts")

    noisy = daily["std"].mean() > 15
    print("\nVerdict:", "NOISY intraday basis — per-bar adjustment is appropriate." if noisy else
          "SMOOTH basis — simple per-bar adjustment is reasonable.")


if __name__ == "__main__":
    main()
