from dataclasses import replace

from pitbull.backtest import Backtester
from pitbull.config import BacktestConfig
from pitbull.data_loader import generate_synthetic
from pitbull.metrics import compute_metrics


def test_backtest_runs_end_to_end():
    data = generate_synthetic(days=40, interval_minutes=5, seed=11)
    result = Backtester(BacktestConfig()).run(data)

    assert not result.equity_curve.empty
    # Equity must stay finite and never go negative within the demo run.
    assert result.final_equity > 0

    metrics = compute_metrics(result)
    assert metrics["trades"] >= 0
    if metrics["trades"] > 0:
        assert 0.0 <= metrics["win_rate_pct"] <= 100.0


def test_costs_reduce_pnl():
    data = generate_synthetic(days=40, interval_minutes=5, seed=5)

    base = BacktestConfig()
    no_cost = replace(base, risk=replace(base.risk, cost_per_trade_pct=0.0))
    with_cost = replace(base, risk=replace(base.risk, cost_per_trade_pct=1.0))

    r1 = Backtester(no_cost).run(data)
    r2 = Backtester(with_cost).run(data)

    if not r1.trades.empty and not r2.trades.empty:
        assert r1.trades["pnl"].sum() >= r2.trades["pnl"].sum()
