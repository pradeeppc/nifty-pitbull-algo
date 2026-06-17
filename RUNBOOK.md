# Runbook — live paper testing

Forward-test the **EMA20 + VWAP pullback** strategy on live Groww data.
**No real orders are placed.**

| | |
|---|---|
| Market hours | Mon–Fri **09:15–15:30 IST** (NSE holidays excluded) |
| Signal window | **09:30–11:00** new entries only |
| Square-off | **15:15** |
| Default live flags | `--writers` (PCR + OI writer gate) |

Outside market hours, `--once` still runs plumbing but usually shows no fresh signal.

---

## Strategy quick reference

**Long (CE):** price above EMA20 → pullback to VWAP → green resume bar → ADX 40–55
and rising → passes gap/resumption/waterfall filters → inside morning window.

**Short (PE):** mirror below EMA20 / VWAP.

**Exits (index-based, same in backtest and paper):**

1. Stop at **1.5× ATR** from entry spot  
2. **50% off at 1R**, stop to breakeven  
3. **Remainder at 2R**  
4. Intrabar polling every ~20s while in a position  

**Risk:** ₹8k risk per trade @ ₹1L capital (scales with `--capital`); day halts after
~₹16k loss; max 3 trades/day; 30% deploy cap.

**Expiry Tuesday:** half size after 10:30; no entries after 12:00; wider VWAP band.

---

## TL;DR — daily commands

```bash
cd /home/pradeep/projects/nifty-pitbull-algo
source .venv/bin/activate

./run.sh start       # paper trader with --writers (background, logged)
./run.sh status
./run.sh logs        # tail session log (Ctrl-C stops tail only)
./run.sh summary     # one-line daily summary
./run.sh restart     # use after any code change
./run.sh stop
```

Override flags: `./run.sh restart --pcr` (PCR only, no writer walls).

---

## One-time setup

1. Python venv + `pip install -r requirements.txt`
2. `.env` with `API_KEY` and `SECRET_KEY` (Groww key/secret flow)
3. Pre-market: `python -m scripts.paper_trade --check`

The trader refreshes the Groww token automatically during long sessions.

---

## Pre-market checklist (before 09:15)

```bash
source .venv/bin/activate
python -m scripts.paper_trade --check    # ATM CE/PE symbols + live LTPs
python -m scripts.paper_trade --once     # one full bar of logic
```

**Pass criteria:**

- `--check` prints NIFTY spot and both ATM option LTPs  
- `--once` completes without auth or instrument errors  
- If yesterday’s session crashed: `./run.sh restart`

---

## During the session

### Start (recommended)

```bash
./run.sh start
```

Equivalent manual start:

```bash
nohup python -m scripts.paper_trade --writers > reports/paper_session.log 2>&1 &
```

### What the trader does each 5-min bar

1. Fetch recent NIFTY candles (+ futures VWAP merge when available)  
2. Compute signals (same code as backtester)  
3. If flat and signal fires → apply PCR/writer gate → size position → **paper buy** at option LTP  
4. If in position → manage exits on index 1R/2R (+ intrabar polls)  
5. Append closed trades to `reports/paper_trades.csv`  

### Live-only filters (`--writers`)

| Gate | Effect |
|------|--------|
| PCR | CE when PCR ≥ 1.0; PE when PCR ≤ 0.7; dead zone 0.7–1.0 blocks |
| ATM OI | Writers must not dominate the direction you’re buying |
| OI walls | Block CE near heavy call-OI above spot; PE near put-OI below |

Blocked entries are recorded in `reports/signal_shadow.csv` for later review.

---

## Monitoring

```bash
./run.sh logs
# or
tail -f reports/paper_session.log
```

**Log patterns:**

| Line | Meaning |
|------|---------|
| `No signal on bar ...` | Flat, no setup |
| `Signal CE but PCR/writer gate blocked` | Setup filtered live-only |
| `PAPER BUY CE ...` | Simulated entry |
| `HOLD ... stop= ... 1R= ... 2R= ...` | Managing open trade |
| `INTRA-BAR STOP ...` | Exit between bars |
| `PAPER EXIT [target] ...` | Closed trade |

**Trade ledger:**

```bash
column -t -s, reports/paper_trades.csv | less -S
```

Key columns: `entry_time`, `direction`, `entry_premium`, `exit_premium`, `pnl`,
`reason`, `equity`, `index_r`, `realized_multiple` (when logged).

**End of day:**

```bash
./run.sh summary
# or
python -m scripts.check_live_readiness --summary
```

---

## After several weeks — readiness

```bash
python -m scripts.check_live_readiness
```

Needs **≥20 full exits** in `fill_quality.csv` before a fill-quality verdict.

| Verdict | Meaning |
|---------|---------|
| `need_more_trades` | Keep paper running |
| `caution` | Premium moves lag index R — review sizing |
| `go_live_candidate` | Paper multiple ≈ 1.0 — still not a guarantee |

Also review:

- Running P&L and max drawdown in `paper_trades.csv`  
- `signal_shadow_summary.json` — are blocked signals worse than taken trades?  
- `daily_summary.log` — day-over-day consistency  

---

## Stop / restart

```bash
./run.sh stop
./run.sh restart --writers
```

If a zombie process survives: `pkill -f scripts.paper_trade` then `./run.sh start`.

---

## Backtest before / between paper runs

Sanity-check code changes on saved CSV (no API needed):

```bash
python -m scripts.run_backtest --csv data/nifty_5min.csv
```

Use `--with-futures-vwap` data for VWAP closer to live. PCR/writer gates are **not**
in backtests.

---

## Troubleshooting

| Symptom | Action |
|---------|--------|
| Auth / token errors | Check `.env`; restart trader |
| `No candle data` | Market closed or API issue; retry `--once` |
| No trades for days | Normal — morning window + filters are strict |
| `Sizing returned 0 lots` | Premium too high vs risk budget or deploy cap |
| Stop on entry bar only in backtest | Same-bar stop ignored until bar after entry (by design) |

---

## Rules of engagement

1. **Do not trade real money** until paper shows a stable edge over many days.  
2. **Do not disable `--writers`** for the first forward test — you won’t know what PCR blocked.  
3. **Restart after code changes** — `./run.sh restart`.  
4. **Rotate API secrets** if leaked (Groww developer portal).  
5. This is research tooling, not investment advice.

---

## File map

```
reports/
  paper_trades.csv       # master trade log
  paper_session.log      # verbose session output
  fill_quality.csv       # index R vs premium R per exit
  signal_shadow.csv      # PCR/writer-blocked hypotheticals
  daily_summary.log      # one-liners
  live_readiness.json    # last readiness check output
```
