import pandas as pd

from pitbull.data_loader import merge_futures_vwap
from pitbull.instruments import nifty_nearest_future


def test_merge_futures_vwap_basis_adjusts_to_index():
    idx = pd.date_range("2024-06-03 09:15", periods=4, freq="5min")
    index = pd.DataFrame(
        {"open": [100, 101, 102, 103], "high": [101, 102, 103, 104],
         "low": [99, 100, 101, 102], "close": [100.5, 101.5, 102.5, 103.5]},
        index=idx,
    )
    fut = pd.DataFrame(
        {"open": [101, 102, 103, 104], "high": [102, 103, 104, 105],
         "low": [100, 101, 102, 103], "close": [101.5, 102.5, 103.5, 104.5],
         "volume": [1000, 2000, 1500, 1800]},
        index=idx,
    )
    merged = merge_futures_vwap(index, fut)
    # VWAP in index space should be near index prices, not futures prices.
    assert merged["vwap"].notna().all()
    assert (merged["vwap"] - merged["close"]).abs().max() < 5.0


def test_nifty_nearest_future_picks_front_month():
    instruments = pd.DataFrame({
        "underlying_symbol": ["NIFTY", "NIFTY"],
        "segment": ["FNO", "FNO"],
        "instrument_type": ["FUT", "FUT"],
        "expiry_date": ["2026-06-24", "2026-07-01"],
        "groww_symbol": ["NSE-NIFTY-FUT-A", "NSE-NIFTY-FUT-B"],
        "trading_symbol": ["NIFTY25JUNFUT", "NIFTY25JULFUT"],
    })
    row = nifty_nearest_future(instruments, pd.Timestamp("2026-06-16").date())
    assert row["groww_symbol"] == "NSE-NIFTY-FUT-A"
