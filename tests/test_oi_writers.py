import pytest

from pitbull.config import StrategyConfig
from pitbull.oi_writers import (
    WriterSnapshot,
    compute_writer_snapshot,
    strike_oi_dataframe,
    writer_allows_direction,
    writer_in_dead_zone,
)


def _chain():
    return {
        "underlying_ltp": 23600.0,
        "strikes": {
            "23000": {"CE": {"open_interest": 100}, "PE": {"open_interest": 400}},
            "23600": {"CE": {"open_interest": 200}, "PE": {"open_interest": 300}},
            "24200": {"CE": {"open_interest": 700}, "PE": {"open_interest": 100}},
        },
    }


def test_writer_snapshot_atm_and_walls():
    snap = compute_writer_snapshot(_chain(), band=1000)
    assert snap.atm_strike == 23600.0
    assert snap.atm_call_oi == 200
    assert snap.atm_put_oi == 300
    assert snap.atm_put_call_ratio == pytest.approx(1.5)
    assert snap.max_call_strike == 24200.0
    assert snap.max_call_oi == 700
    assert snap.max_put_strike == 23000.0
    assert snap.max_put_oi == 400


def test_writer_allows_ce_when_puts_dominate():
    snap = WriterSnapshot(
        pcr=1.2, call_oi=200, put_oi=300, n_strikes=1, spot=23600.0,
        atm_strike=23600.0, atm_call_oi=200, atm_put_oi=300,
        max_call_strike=24200.0, max_call_oi=700,
        max_put_strike=23000.0, max_put_oi=400,
    )
    cfg = StrategyConfig(use_oi_writer_filter=True, use_pcr_filter=True)
    assert writer_allows_direction(snap, "CE", cfg)
    assert not writer_allows_direction(snap, "PE", cfg)


def test_writer_blocks_ce_near_call_wall():
    snap = WriterSnapshot(
        pcr=1.2, call_oi=500, put_oi=400, n_strikes=2, spot=23600.0,
        atm_strike=23600.0, atm_call_oi=200, atm_put_oi=300,
        max_call_strike=23650.0, max_call_oi=900,
        max_put_strike=23000.0, max_put_oi=100,
    )
    cfg = StrategyConfig(
        use_oi_writer_filter=True,
        use_pcr_filter=True,
        writer_wall_pts=150.0,
        writer_wall_oi_ratio=1.5,
    )
    assert not writer_allows_direction(snap, "CE", cfg)


def test_strike_oi_dataframe():
    df = strike_oi_dataframe(_chain(), band=1000)
    assert len(df) == 3
    assert list(df.columns) == ["strike", "call_oi", "put_oi"]
    assert df.iloc[1]["strike"] == 23600.0


def test_writer_dead_zone():
    snap = WriterSnapshot(
        pcr=0.85, call_oi=1, put_oi=1, n_strikes=1, spot=100.0,
        atm_strike=100.0, atm_call_oi=1, atm_put_oi=1,
        max_call_strike=None, max_call_oi=0,
        max_put_strike=None, max_put_oi=0,
    )
    cfg = StrategyConfig(use_pcr_filter=True, pcr_bull_min=1.0, pcr_bear_max=0.7)
    assert writer_in_dead_zone(snap, cfg)
