"""Live paper-trading engine: forward-test the strategy without real orders.

This runs the *same* signal + risk logic as the backtester, but on live Groww
data, and -- crucially -- it prices simulated fills on the **real option LTP**
quoted from Groww (not the Black-Scholes model). That makes the forward test more
realistic than the backtest, and it's the only way to gather genuine
out-of-sample evidence given Groww's ~3-month intraday history limit.

No real orders are ever placed. Trades are appended to ``reports/paper_trades.csv``.
"""

from __future__ import annotations

import time as _time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from loguru import logger

from . import instruments as instr
from . import oi_writers as oi_mod
from . import pcr as pcr_mod
from .config import BacktestConfig
from .exits import evaluate_live_exit, index_r_levels
from .fill_quality import compute_fill_quality
from .sizing import expiry_day_size_scale
from .presets import default_config
from .risk import RiskManager
from .shadow_signals import ShadowTracker
from .stops import stop_spot_for_entry
from .session_summary import print_and_log_summary
from .signals import SIGNAL_CALL, SIGNAL_PUT, generate_signals
from .timing import MARKET_CLOSE, minutes_to_expiry, parse_hhmm

REPORTS = Path(__file__).resolve().parent.parent / "reports"

# Near-the-money window (index points) used for the PCR sentiment reading.
PCR_BAND = 500.0


@dataclass
class LivePosition:
    direction: str
    option_symbol: str
    strike: float
    entry_time: str
    entry_index: float
    entry_premium: float
    stop_spot: float
    stop_premium: float
    risk_points: float
    partial_target_spot: float
    hard_target_spot: float
    initial_stop_premium: float
    total_lots: int
    remaining_lots: int
    lot_size: int
    partial_done: bool = False
    realized_pnl: float = 0.0


class PaperTrader:
    def __init__(
        self,
        client,
        cfg: BacktestConfig | None = None,
        lookback_days: int = 5,
        make_client=None,
        token_ttl_seconds: int = 3000,
    ):
        self.client = client
        self.cfg = cfg or default_config()
        self.risk = RiskManager(self.cfg.risk)
        self.position: LivePosition | None = None
        self._last_ts: pd.Timestamp | None = None
        self._last_row: pd.Series | None = None
        self.lookback_days = lookback_days
        # Optional factory to mint a fresh client/token; Groww tokens are
        # short-lived, so we refresh periodically across a full session.
        self._make_client = make_client
        self._token_ttl = token_ttl_seconds
        self._client_ts = _time.time()
        self._instruments: pd.DataFrame | None = None
        self._square_off = parse_hhmm(self.cfg.strategy.square_off)
        self._fno = getattr(client, "SEGMENT_FNO", "FNO")
        self._nse = getattr(client, "EXCHANGE_NSE", "NSE")
        self._cash = getattr(client, "SEGMENT_CASH", "CASH")
        self._last_writer_snap: oi_mod.WriterSnapshot | None = None
        self.shadow = ShadowTracker(self.cfg, REPORTS / "signal_shadow.csv")
        self.fill_quality_file = REPORTS / "fill_quality.csv"
        REPORTS.mkdir(parents=True, exist_ok=True)
        self.trades_file = REPORTS / "paper_trades.csv"

    # --------------------------------------------------------------- data access
    def _instr(self) -> pd.DataFrame:
        if self._instruments is None:
            self._instruments = instr.nifty_options(self.client.get_all_instruments())
        return self._instruments

    def _fetch_candles(self) -> pd.DataFrame:
        from .data_loader import fetch_groww_candles, merge_futures_vwap, merge_vix

        end = datetime.now()
        start = end - timedelta(days=self.lookback_days)
        interval = self.cfg.strategy.interval_minutes
        df = fetch_groww_candles(
            self.client, "NSE-NIFTY", self._nse, self._cash, start, end, interval, use_cache=False
        )
        if self.cfg.strategy.use_futures_vwap:
            try:
                fut_row = instr.nifty_nearest_future(self._instr(), end.date())
                fut_sym = str(fut_row.get("groww_symbol") or fut_row.get("trading_symbol"))
                fut_df = fetch_groww_candles(
                    self.client, fut_sym, self._nse, self._fno, start, end, interval, use_cache=False
                )
                if not fut_df.empty:
                    df = merge_futures_vwap(df, fut_df)
                    logger.info(f"Attached futures VWAP from {fut_sym}")
            except Exception as exc:
                logger.warning(f"Futures VWAP unavailable, using proxy VWAP: {exc}")
        try:
            vix = fetch_groww_candles(
                self.client, "NSE-INDIAVIX", self._nse, self._cash, start, end, interval, use_cache=False
            )
            if not vix.empty:
                df = merge_vix(df, vix)
        except Exception as exc:  # VIX is optional; fall back to default IV
            logger.warning(f"VIX fetch failed, using default IV: {exc}")
        return df

    def _option_ltp(self, trading_symbol: str) -> float | None:
        quote = self.client.get_quote(
            trading_symbol=trading_symbol, exchange=self._nse, segment=self._fno
        )
        return instr.extract_ltp(quote)

    def _index_ltp(self) -> float | None:
        quote = self.client.get_quote(
            trading_symbol="NSE-NIFTY", exchange=self._nse, segment=self._cash
        )
        return instr.extract_ltp(quote)

    def _iv(self, row: pd.Series) -> float:
        v = row.get("vix")
        if self.cfg.strategy.use_vix_for_iv and v is not None and v > 0:
            return float(v) / 100.0
        return self.cfg.strategy.default_iv

    def _writer_gate_allows(self, direction: str, ts: pd.Timestamp, row: pd.Series | None = None) -> bool:
        """Live PCR / OI writer gate (no-op unless ``use_pcr_filter`` or ``use_oi_writer_filter``).

        * **PCR** — put OI / call OI ratio (contrarian sentiment).
        * **Writer filter** — ATM put vs call dominance + OI walls (resistance/support).
        """
        s = self.cfg.strategy
        if not (s.use_pcr_filter or s.use_oi_writer_filter):
            return True
        band = s.oi_writer_band if s.use_oi_writer_filter else PCR_BAND
        try:
            expiry = instr.nearest_expiry(self._instr(), ts.date())
            if s.use_oi_writer_filter:
                snap = oi_mod.fetch_writer_snapshot(self.client, expiry, band=band)
            else:
                pcr_snap = pcr_mod.fetch_pcr(self.client, expiry, band=band)
                snap = oi_mod.WriterSnapshot(
                    pcr=pcr_snap.pcr,
                    call_oi=pcr_snap.call_oi,
                    put_oi=pcr_snap.put_oi,
                    n_strikes=pcr_snap.n_strikes,
                    spot=pcr_snap.underlying_ltp,
                    atm_strike=None,
                    atm_call_oi=0.0,
                    atm_put_oi=0.0,
                    max_call_strike=None,
                    max_call_oi=0.0,
                    max_put_strike=None,
                    max_put_oi=0.0,
                )
        except Exception as exc:
            logger.warning(f"OI/PCR fetch failed, skipping filter for this bar: {exc}")
            return True

        self._last_writer_snap = snap

        if oi_mod.writer_in_dead_zone(snap, s):
            logger.info(
                f"PCR={snap.pcr:.4f} in dead zone "
                f"({s.pcr_bear_max}–{s.pcr_bull_min}) — no entry"
            )
            return False

        ok = oi_mod.writer_allows_direction(snap, direction, s)
        if ok and s.pcr_require_price_agreement and row is not None:
            close = float(row["close"])
            fast = float(row.get("fast_ma", row.get("fast_ema", close)))
            if direction == SIGNAL_CALL and close < fast:
                logger.info(
                    f"Writers allow CE but price {close:.1f} < fast EMA {fast:.1f} — blocked"
                )
                ok = False
            elif direction == SIGNAL_PUT and close > fast:
                logger.info(
                    f"Writers allow PE but price {close:.1f} > fast EMA {fast:.1f} — blocked"
                )
                ok = False

        if ok:
            msg = (
                f"PCR={snap.pcr:.2f} CE_OI={snap.call_oi:.0f} PE_OI={snap.put_oi:.0f}"
            )
            if s.use_oi_writer_filter and snap.atm_strike is not None:
                msg += (
                    f" | ATM {snap.atm_strike:.0f}: PE/CE={snap.atm_put_call_ratio:.2f}"
                    f" call_wall={snap.max_call_strike} put_wall={snap.max_put_strike}"
                )
            logger.info(f"{msg} — allows {direction}")
        else:
            msg = f"PCR={snap.pcr:.2f} CE_OI={snap.call_oi:.0f} PE_OI={snap.put_oi:.0f}"
            if s.use_oi_writer_filter and snap.atm_strike is not None:
                msg += f" | ATM PE/CE={snap.atm_put_call_ratio:.2f}"
            logger.info(f"{msg} — blocks {direction}")
        return ok

    # backward-compatible alias
    _pcr_allows = _writer_gate_allows

    # ------------------------------------------------------------------ trading
    def _enter(self, direction: str, row: pd.Series, ts: pd.Timestamp) -> None:
        spot, atr = float(row["close"]), float(row["atr"])
        if not atr > 0:
            return
        opt_type = "CE" if direction == SIGNAL_CALL else "PE"
        contract = instr.find_atm_option(
            self._instr(), spot, opt_type, ts.date(),
            self.cfg.option.strike_step, self.cfg.option.moneyness,
            skip_0dte=self.cfg.option.skip_0dte,
        )
        symbol = contract["trading_symbol"]
        ltp = self._option_ltp(symbol)
        if not ltp or ltp <= 0:
            logger.warning(f"No LTP for {symbol}; skipping entry")
            return

        iv = self._iv(row)
        stop_spot = stop_spot_for_entry(direction, row, self.cfg.risk)

        # Size using a BS-scaled estimate of the option's value at the stop.
        t = minutes_to_years(
            minutes_to_expiry(
                ts.to_pydatetime(),
                self.cfg.option.expiry_weekday,
                self.cfg.option.expiry_weeks_ahead,
            )
        )
        strike = float(contract["strike"])
        entry_bs = black_scholes(spot, strike, t, iv, opt_type, self.cfg.option.risk_free_rate).price
        stop_bs = black_scholes(stop_spot, strike, t, iv, opt_type, self.cfg.option.risk_free_rate).price
        stop_prem_est = ltp * (stop_bs / entry_bs) if entry_bs > 0 else ltp * 0.7

        size_scale = expiry_day_size_scale(ts, self.cfg)
        sizing = self.risk.size_position(ltp, stop_prem_est, self.cfg.option.lot_size, size_scale=size_scale)
        if sizing.lots <= 0:
            logger.info(f"Sizing returned 0 lots for {symbol}; skipping")
            return

        risk_pts, partial_tgt, hard_tgt = index_r_levels(spot, stop_spot, opt_type, self.cfg)
        self.position = LivePosition(
            direction=opt_type, option_symbol=symbol, strike=strike,
            entry_time=str(ts), entry_index=spot, entry_premium=ltp,
            stop_spot=stop_spot, stop_premium=round(stop_prem_est, 2),
            risk_points=risk_pts, partial_target_spot=partial_tgt, hard_target_spot=hard_tgt,
            initial_stop_premium=round(stop_prem_est, 2),
            total_lots=sizing.lots, remaining_lots=sizing.lots,
            lot_size=self.cfg.option.lot_size,
        )
        logger.success(
            f"PAPER BUY {opt_type} {symbol} x{sizing.lots} @ Rs {ltp} "
            f"(index {spot:.1f}, stop {stop_spot:.1f}, 1R {partial_tgt:.1f}, 2R {hard_tgt:.1f})"
        )

    def _apply_exit_decision(self, decision, ltp: float, ts: pd.Timestamp, exit_spot: float) -> None:
        p = self.position
        assert p is not None
        if decision.reason == "partial" and decision.partial_frac > 0:
            self._partial_exit(ltp, ts, decision.partial_frac)
        else:
            self._exit(ltp, ts, decision.reason, exit_spot=exit_spot)

    def _manage(self, row: pd.Series, ts: pd.Timestamp) -> None:
        p = self.position
        assert p is not None
        ltp = self._option_ltp(p.option_symbol) or p.entry_premium
        decision = evaluate_live_exit(
            direction=p.direction,
            entry_premium=p.entry_premium,
            entry_time=pd.Timestamp(p.entry_time),
            ltp=ltp,
            stop_premium=p.stop_premium,
            ts=ts,
            square_off_time=self._square_off,
            cfg=self.cfg,
            partial_done=p.partial_done,
            remaining_lots=p.remaining_lots,
            entry_spot=p.entry_index,
            stop_spot=p.stop_spot,
            bar_high=float(row["high"]),
            bar_low=float(row["low"]),
            bar_close=float(row["close"]),
            total_lots=p.total_lots,
        )
        if decision:
            self._apply_exit_decision(decision, ltp, ts, exit_spot=float(row["close"]))
        else:
            logger.info(
                f"HOLD {p.option_symbol} ltp={ltp} index={float(row['close']):.1f} "
                f"stop={p.stop_spot:.1f} 1R={p.partial_target_spot:.1f} 2R={p.hard_target_spot:.1f} "
                f"lots={p.remaining_lots}/{p.total_lots}"
            )

    def _partial_exit(self, ltp: float, ts: pd.Timestamp, frac: float) -> None:
        p = self.position
        assert p is not None
        partial_lots = max(1, int(round(p.total_lots * frac)))
        partial_lots = min(partial_lots, p.remaining_lots - 1) if p.remaining_lots > 1 else 0
        if partial_lots < 1:
            p.stop_premium = p.entry_premium
            p.partial_done = True
            return
        qty = partial_lots * p.lot_size
        gross = (ltp - p.entry_premium) * qty
        cost = self.cfg.risk.cost_per_trade_pct / 100.0 * p.entry_premium * qty
        p.realized_pnl += gross - cost
        p.remaining_lots -= partial_lots
        p.partial_done = True
        p.stop_spot = p.entry_index
        p.stop_premium = p.entry_premium
        exit_spot = float(self._last_row["close"]) if self._last_row is not None else p.entry_index
        self._log_fill_quality(p, ltp, exit_spot, ts, "partial", leg="partial")
        logger.success(
            f"PAPER PARTIAL [{partial_lots} lots] {p.option_symbol} @ Rs {ltp} "
            f"pnl=Rs {gross - cost:.0f}; index stop -> breakeven {p.entry_index:.1f}"
        )

    def _log_fill_quality(
        self,
        p: LivePosition,
        exit_premium: float,
        exit_spot: float,
        ts: pd.Timestamp,
        reason: str,
        leg: str = "full",
    ) -> None:
        fq = compute_fill_quality(
            direction=p.direction,
            entry_spot=p.entry_index,
            exit_spot=exit_spot,
            risk_points=p.risk_points,
            entry_premium=p.entry_premium,
            exit_premium=exit_premium,
            initial_stop_premium=p.initial_stop_premium,
        )
        record = {
            "exit_time": str(ts),
            "direction": p.direction,
            "symbol": p.option_symbol,
            "leg": leg,
            "reason": reason,
            "index_r": fq.index_r,
            "premium_r": fq.premium_r,
            "realized_multiple": fq.realized_multiple,
            "entry_index": p.entry_index,
            "exit_index": exit_spot,
            "entry_premium": p.entry_premium,
            "exit_premium": exit_premium,
        }
        header = not self.fill_quality_file.exists()
        pd.DataFrame([record]).to_csv(self.fill_quality_file, mode="a", header=header, index=False)
        if fq.realized_multiple is not None:
            logger.info(
                f"FILL QUALITY [{leg}] index_R={fq.index_r:.2f} prem_R={fq.premium_r:.2f} "
                f"realized_multiple={fq.realized_multiple:.2f}"
            )

    def _exit(self, ltp: float, ts: pd.Timestamp, reason: str, exit_spot: float | None = None) -> None:
        p = self.position
        assert p is not None
        spot = exit_spot if exit_spot is not None else self._index_ltp()
        if spot is None:
            spot = p.entry_index
        qty = p.remaining_lots * p.lot_size
        gross = (ltp - p.entry_premium) * qty
        cost = self.cfg.risk.cost_per_trade_pct / 100.0 * p.entry_premium * qty
        net = p.realized_pnl + gross - cost
        self.risk.record_trade(net)
        self._log_fill_quality(p, ltp, float(spot), ts, reason, leg="full")

        record = {
            **asdict(p), "exit_time": str(ts), "exit_premium": ltp,
            "exit_index": float(spot), "pnl": round(net, 2), "reason": reason,
            "equity": round(self.risk.equity, 2),
        }
        fq = compute_fill_quality(
            direction=p.direction,
            entry_spot=p.entry_index,
            exit_spot=float(spot),
            risk_points=p.risk_points,
            entry_premium=p.entry_premium,
            exit_premium=ltp,
            initial_stop_premium=p.initial_stop_premium,
        )
        record["index_r"] = fq.index_r
        record["premium_r"] = fq.premium_r
        record["realized_multiple"] = fq.realized_multiple
        self._append_trade(record)
        logger.success(
            f"PAPER EXIT [{reason}] {p.option_symbol} @ Rs {ltp} "
            f"pnl=Rs {net:.0f} equity=Rs {self.risk.equity:.0f} "
            f"realized_mult={fq.realized_multiple}"
        )
        self.position = None

    def _append_trade(self, record: dict) -> None:
        df = pd.DataFrame([record])
        header = not self.trades_file.exists()
        df.to_csv(self.trades_file, mode="a", header=header, index=False)

    # --------------------------------------------------------------------- loop
    def _maybe_refresh_token(self) -> None:
        """Mint a fresh client/token if the current one is near expiry."""
        if self._make_client and (_time.time() - self._client_ts) > self._token_ttl:
            try:
                self.client = self._make_client()
                self._client_ts = _time.time()
                logger.info("Refreshed Groww access token")
            except Exception:
                logger.exception("Token refresh failed; keeping existing client")

    def step(self) -> None:
        """Process one completed bar: manage an open position, else look to enter."""
        self._maybe_refresh_token()
        data = generate_signals(self._fetch_candles(), self.cfg.strategy)
        if data.empty:
            logger.warning("No candle data returned")
            return
        ts, row = data.index[-1], data.iloc[-1]
        self._last_ts, self._last_row = ts, row
        self.risk.on_bar(ts)

        if self.position is not None:
            self._manage(row, ts)

        self.shadow.update_bar(row, ts)

        if self.position is None:
            signal = row["signal"]
            if signal in (SIGNAL_CALL, SIGNAL_PUT):
                allowed, why = self.risk.can_open()
                if not allowed:
                    logger.info(f"Signal {signal} but risk blocked: {why}")
                elif not self._pcr_allows(signal, ts, row):
                    logger.info(f"Signal {signal} but PCR/writer gate blocked entry")
                    self.shadow.record_block(signal, row, ts, "pcr_or_writer")
                else:
                    self._enter(signal, row, ts)
            else:
                logger.info(f"No signal on bar {ts} (index {float(row['close']):.1f})")

    def _intrabar_check(self) -> bool:
        """Poll NIFTY index + option LTP; exit on index stop / 1R / 2R between bars."""
        p = self.position
        if p is None:
            return False
        now = datetime.now().time()
        if now >= self._square_off:
            return False  # let the bar-close path handle the timed square-off
        spot = self._index_ltp()
        ltp = self._option_ltp(p.option_symbol)
        if spot is None or spot <= 0 or ltp is None or ltp <= 0:
            return False
        now_ts = pd.Timestamp(datetime.now())
        decision = evaluate_live_exit(
            direction=p.direction,
            entry_premium=p.entry_premium,
            entry_time=pd.Timestamp(p.entry_time),
            ltp=ltp,
            stop_premium=p.stop_premium,
            ts=now_ts,
            square_off_time=self._square_off,
            cfg=self.cfg,
            partial_done=p.partial_done,
            remaining_lots=p.remaining_lots,
            entry_spot=p.entry_index,
            stop_spot=p.stop_spot,
            bar_high=spot,
            bar_low=spot,
            bar_close=spot,
            total_lots=p.total_lots,
        )
        if decision and decision.reason in ("stop", "target", "partial", "expiry_time"):
            tag = f"{decision.reason}_intrabar"
            logger.warning(
                f"INTRA-BAR {tag.upper()} {p.option_symbol} index={spot:.1f} ltp Rs {ltp}"
            )
            if decision.reason == "partial":
                self._apply_exit_decision(decision, ltp, now_ts, exit_spot=spot)
            else:
                self._exit(ltp, now_ts, tag, exit_spot=spot)
            return decision.reason != "partial"
        logger.debug(
            f"watch {p.option_symbol} index={spot:.1f} stop={p.stop_spot:.1f} "
            f"1R={p.partial_target_spot:.1f} 2R={p.hard_target_spot:.1f} ltp Rs {ltp}"
        )
        return False

    def _wait_to_next_bar(self) -> None:
        """Sleep until just after the next bar close, watching stops in between.

        While flat, this is a single sleep. While in a position (and intra-bar
        checks are enabled), it wakes every ``intrabar_poll_seconds`` to test the
        stop, exiting early the moment it's breached.
        """
        interval = self.cfg.strategy.interval_minutes * 60
        # +10s buffer so the just-closed candle is available from the API.
        target = _time.time() + (interval - (_time.time() % interval)) + 10
        poll = max(1, self.cfg.risk.intrabar_poll_seconds)
        secs = target - _time.time()
        if self.position is not None and self.cfg.risk.intrabar_stop_check:
            logger.info(
                f"Holding {self.position.option_symbol}: checking stop every {poll}s "
                f"for {secs:.0f}s until next bar"
            )
        else:
            logger.debug(f"Flat: sleeping {secs:.0f}s to next bar close")

        while True:
            remaining = target - _time.time()
            if remaining <= 0:
                return
            watching = self.position is not None and self.cfg.risk.intrabar_stop_check
            _time.sleep(min(poll, remaining) if watching else remaining)
            if watching:
                try:
                    self._intrabar_check()
                except Exception:  # a flaky quote must never kill the loop
                    logger.exception("intra-bar stop check failed")

    def run(self) -> None:
        """Continuous loop until market close (square-off is handled in ``step``)."""
        logger.info(f"Paper trader started (equity Rs {self.risk.equity:.0f})")
        while datetime.now().time() < MARKET_CLOSE:
            self._wait_to_next_bar()
            try:
                self.step()
            except Exception:  # never let one bad bar kill the session
                logger.exception("step() failed")
        if self.position is not None:
            self.step()  # final square-off
        logger.info(f"Session ended. Equity Rs {self.risk.equity:.0f}")
        try:
            print_and_log_summary(
                REPORTS,
                day_pnl=self.risk.day_pnl,
                trades_today=self.risk._day_trades,
                day_start_equity=self.risk._day_start_equity,
                max_trades=self.cfg.risk.max_trades_per_day,
            )
        except Exception:
            logger.exception("session summary failed")
