"""Daily session summary tests."""

from datetime import date
from pathlib import Path

from pitbull.session_summary import (
    SessionSummary,
    build_session_summary,
    fill_quality_verdict,
    readiness_label,
)


def test_readiness_labels():
    assert readiness_label("go_live_confident") == "GO (100% size)"
    assert readiness_label("go_live_cautious") == "GO (70% size)"
    assert readiness_label("half_size_only") == "GO (50% size)"
    assert readiness_label("do_not_go_live") == "STOP"
    assert "BUILD" in readiness_label("insufficient_data", n_exits=5)


def test_one_liner_format():
    s = SessionSummary(
        session_date="2026-06-17",
        trades_today=2,
        max_trades=3,
        day_pnl=4200.0,
        daily_dd_pct=0.0,
        median_realized_multiple=0.78,
        pcr_blocked_today=1,
        pcr_blocked_total=3,
        fill_exits_total=22,
        readiness_verdict="go_live_cautious",
        readiness_label="GO (70% size)",
    )
    line = s.one_liner()
    assert "2026-06-17" in line
    assert "Trades: 2/3" in line
    assert "+₹4,200" in line
    assert "0.78" in line
    assert "GO (70% size)" in line


def test_build_from_reports(tmp_path: Path):
    trades = tmp_path / "paper_trades.csv"
    trades.write_text(
        "exit_time,pnl,equity\n"
        "2026-06-17 15:10:00,1000,101000\n"
        "2026-06-17 15:12:00,-200,100800\n"
    )
    fill = tmp_path / "fill_quality.csv"
    fill.write_text(
        "leg,realized_multiple\n"
        + "full,0.8\n" * 20
    )
    s = build_session_summary(tmp_path, session_date=date(2026, 6, 17))
    assert s.trades_today == 2
    assert s.day_pnl == 800.0
    assert s.readiness_verdict == "go_live_cautious"
