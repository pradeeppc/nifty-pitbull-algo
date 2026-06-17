"""Daily go/no-go checkpoint from paper forward-test logs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pitbull.session_summary import build_session_summary, print_and_log_summary

REPORTS = Path(__file__).resolve().parent.parent / "reports"


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper forward-test readiness check")
    parser.add_argument("--min-trades", type=int, default=20, help="minimum full exits for fill verdict")
    parser.add_argument("--reports", type=Path, default=REPORTS)
    parser.add_argument(
        "--summary",
        action="store_true",
        help="print one-line daily summary only (also written to daily_summary.log)",
    )
    args = parser.parse_args()

    if args.summary:
        print_and_log_summary(args.reports, min_trades=args.min_trades)
        return

    fill_path = args.reports / "fill_quality.csv"
    shadow_path = args.reports / "signal_shadow.csv"
    trades_path = args.reports / "paper_trades.csv"

    fill_df = pd.read_csv(fill_path) if fill_path.exists() else pd.DataFrame()
    shadow_df = pd.read_csv(shadow_path) if shadow_path.exists() else pd.DataFrame()
    trades_df = pd.read_csv(trades_path) if trades_path.exists() else pd.DataFrame()

    summary = build_session_summary(args.reports, min_trades=args.min_trades)
    fill = {
        "trades": summary.fill_exits_total,
        "median_realized_multiple": summary.median_realized_multiple,
        "verdict": summary.readiness_verdict,
    }
    shadow = {
        "blocked": summary.pcr_blocked_total,
        "closed_shadow": len(shadow_df[shadow_df["event"] == "closed"]) if not shadow_df.empty and "event" in shadow_df.columns else 0,
        "blocked_ce": int((shadow_df[shadow_df.get("event", "") == "blocked"]["direction"] == "CE").sum()) if not shadow_df.empty else 0,
        "blocked_pe": int((shadow_df[shadow_df.get("event", "") == "blocked"]["direction"] == "PE").sum()) if not shadow_df.empty else 0,
        "shadow_avg_index_r": None,
    }
    if not shadow_df.empty and "event" in shadow_df.columns:
        closed = shadow_df[shadow_df["event"] == "closed"]
        if len(closed) and "index_r_result" in closed.columns:
            shadow["shadow_avg_index_r"] = round(float(closed["index_r_result"].mean()), 2)

    print("=" * 50)
    print("  LIVE READINESS CHECK")
    print("=" * 50)
    print(f"  Paper trades logged     : {len(trades_df)}")
    print(f"  Fill-quality full exits : {fill['trades']} (need {args.min_trades}+)")
    if fill["median_realized_multiple"] is not None:
        print(f"  Median realized_multiple: {fill['median_realized_multiple']:.3f}")
    else:
        print("  Median realized_multiple: — (no data yet)")
    print(f"  Fill verdict            : {fill['verdict']}")
    print("-" * 50)
    print(f"  PCR/writer blocked      : {shadow['blocked']} (CE {shadow['blocked_ce']} / PE {shadow['blocked_pe']})")
    print(f"  Shadow resolved         : {shadow['closed_shadow']}")
    if shadow.get("shadow_avg_index_r") is not None:
        print(f"  Shadow avg index-R      : {shadow['shadow_avg_index_r']}")
    print("=" * 50)
    print(f"\nOne-line: {summary.one_liner()}")

    if fill["trades"] < args.min_trades:
        print(f"\n⚠ Need {args.min_trades - fill['trades']} more full exits before a fill-quality verdict.")
    elif fill["verdict"] == "do_not_go_live":
        print("\n✗ DO NOT go live — realized_multiple below 0.50. Investigate spreads/IV.")
    elif fill["verdict"] == "go_live_confident":
        print("\n✓ Fill quality excellent (≥0.85). Size for live with confidence.")
    elif fill["verdict"] == "go_live_cautious":
        print("\n→ Fill quality acceptable (0.70–0.85). Go live; haircut return expectations.")
    elif fill["verdict"] == "half_size_only":
        print("\n→ Significant drag (0.50–0.70). Live at half size only.")

    if shadow["blocked"] > 0 and shadow["shadow_avg_index_r"] is not None and shadow["shadow_avg_index_r"] > 0.3:
        print("⚠ Blocked signals had positive avg index-R — PCR gate may be filtering winners.")

    summary_path = args.reports / "live_readiness.json"
    summary_path.write_text(json.dumps({"fill": fill, "shadow": shadow}, indent=2))
    print(f"\nWrote {summary_path}")


if __name__ == "__main__":
    main()
