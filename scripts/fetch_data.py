"""Download NIFTY index historical candles from Groww and cache them locally.

Requires valid credentials in ``.env`` (see ``.env.example``). Because Groww caps
intraday history (~3 months for 1/5-min candles) and per-request duration, this
script pulls in chunks and concatenates.

Example::

    python -m scripts.fetch_data --groww-symbol "NSE-NIFTY" --interval 5 --days 60 \
        --out data/nifty_5min.csv
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pitbull.auth import get_client  # noqa: E402
from pitbull.data_loader import fetch_groww_candles, merge_futures_vwap, merge_vix  # noqa: E402
from pitbull.instruments import nifty_nearest_future  # noqa: E402

# Max days per request by interval, per Groww docs (kept conservative).
MAX_CHUNK_DAYS = {1: 7, 5: 15, 10: 30, 60: 150, 240: 365, 1440: 1000}


def fetch_range(client, groww_symbol, exchange, segment, start, end, interval) -> pd.DataFrame:
    chunk_days = MAX_CHUNK_DAYS.get(interval, 15)
    frames = []
    cursor = start
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=chunk_days), end)
        df = fetch_groww_candles(client, groww_symbol, exchange, segment, cursor, chunk_end, interval)
        if not df.empty:
            frames.append(df)
        cursor = chunk_end
        time.sleep(0.3)  # stay well under the rate limit
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames)
    return combined[~combined.index.duplicated(keep="first")].sort_index()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Groww historical candles")
    parser.add_argument("--groww-symbol", default="NSE-NIFTY", help="Groww symbol, e.g. NSE-NIFTY")
    parser.add_argument("--exchange", default="NSE")
    parser.add_argument("--segment", default="CASH", help="CASH for the index, FNO for options")
    parser.add_argument("--interval", type=int, default=5)
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--out", required=True, help="output CSV path")
    parser.add_argument(
        "--with-vix",
        action="store_true",
        help="also fetch India VIX and merge it as a 'vix' column (recommended)",
    )
    parser.add_argument("--vix-symbol", default="NSE-INDIAVIX")
    parser.add_argument(
        "--with-futures-vwap",
        action="store_true",
        help="fetch nearest NIFTY future and merge true volume VWAP onto index bars",
    )
    args = parser.parse_args()

    end = datetime.now()
    start = end - timedelta(days=args.days)

    client = get_client()
    df = fetch_range(client, args.groww_symbol, args.exchange, args.segment, start, end, args.interval)

    if df.empty:
        raise SystemExit("No data returned. Check symbol/segment/credentials.")

    if args.with_vix:
        vix = fetch_range(client, args.vix_symbol, args.exchange, "CASH", start, end, args.interval)
        if vix.empty:
            print("Warning: no VIX data returned; saving without a vix column.")
        else:
            df = merge_vix(df, vix)
            print(f"Merged {len(vix)} VIX candles (real implied-vol proxy).")

    if args.with_futures_vwap:
        instruments = client.get_all_instruments()
        fut_row = nifty_nearest_future(instruments, end.date())
        fut_sym = str(fut_row.get("groww_symbol") or fut_row.get("trading_symbol"))
        fut_df = fetch_range(client, fut_sym, args.exchange, "FNO", start, end, args.interval)
        if fut_df.empty:
            print("Warning: no futures data returned; saving without futures VWAP.")
        else:
            df = merge_futures_vwap(df, fut_df)
            print(f"Merged futures VWAP from {fut_sym} ({len(fut_df)} bars).")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out)
    print(f"Saved {len(df)} candles to {out}")


if __name__ == "__main__":
    main()
