import pytest

from pitbull.pcr import compute_pcr


def _chain():
    return {
        "underlying_ltp": 23600.0,
        "strikes": {
            "23000": {"CE": {"open_interest": 100}, "PE": {"open_interest": 400}},
            "23600": {"CE": {"open_interest": 200}, "PE": {"open_interest": 300}},
            "24200": {"CE": {"open_interest": 700}, "PE": {"open_interest": 100}},
        },
    }


def test_compute_pcr_full_chain():
    snap = compute_pcr(_chain())
    assert snap.call_oi == 1000
    assert snap.put_oi == 800
    assert snap.pcr == pytest.approx(0.8)
    assert snap.n_strikes == 3
    assert snap.underlying_ltp == 23600.0


def test_compute_pcr_band_restricts_to_near_money():
    # band=100 keeps only the 23600 strike (others are 600 pts away).
    snap = compute_pcr(_chain(), band=100)
    assert snap.n_strikes == 1
    assert snap.call_oi == 200
    assert snap.put_oi == 300
    assert snap.pcr == pytest.approx(1.5)


def test_compute_pcr_band_too_tight_falls_back_to_full_chain():
    # Spot sits between strikes so band=1 excludes everything -> full-chain fallback.
    chain = _chain()
    chain["underlying_ltp"] = 23300.0
    snap = compute_pcr(chain, band=1)
    assert snap.n_strikes == 3  # fell back rather than dividing by zero


def test_compute_pcr_handles_missing_legs_and_oi():
    chain = {
        "underlying_ltp": 100.0,
        "strikes": {
            "100": {"CE": {}, "PE": {"open_interest": 50}},
            "105": {"PE": {"open_interest": 50}},  # no CE leg at all
        },
    }
    snap = compute_pcr(chain)
    assert snap.call_oi == 0
    assert snap.put_oi == 100
    assert snap.pcr == 0.0  # guarded against divide-by-zero


def test_compute_pcr_rejects_non_dict():
    with pytest.raises(TypeError):
        compute_pcr([1, 2, 3])
