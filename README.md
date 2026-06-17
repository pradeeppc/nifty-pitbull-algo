# Pit Bull — intraday NIFTY options (research + paper trading)

A focused toolkit for **intraday NIFTY index option buying** (ATM weekly CE/PE),
built around Marty Schwartz-style discipline: trade with the trend, confirm before
entry, define the stop first, and cut losses fast.

> **This is research tooling, not a product.** Backtests model option premiums with
> Black-Scholes; the paper trader uses **real option LTPs**. Neither guarantees live
> profitability. Forward-test on paper before risking capital.

---

## The strategy (single config)

There is one strategy — `default_config()` in `pitbull/presets.py` — used by both
backtest and live paper trading.

### Entry — EMA20 trend + VWAP pullback

| Rule | Setting |
|------|---------|
| Trend | CE only above EMA20; PE only below |
| Pullback | Touch VWAP (±0.5× ATR), then resume bar closes back through VWAP |
| Momentum | ADX between **40 and 55** (trending, not exhausted) |
| Window | **09:30–11:00** only (morning first pullback) |
| Gap days | Skip counter-trend side when open gaps ≥0.5% vs prior close |
| Resumption | Bar must have body/range quality after the VWAP touch |
| Waterfall | Skip CE after large bearish bar (and PE after large bullish) |
| Rising ADX | ADX must be rising vs prior bar |
| VIX | No entries when India VIX > 30 |
| VWAP source | **Futures VWAP** when merged in data; else session VWAP on index |

**Weekly expiry (Tuesday):** wider pullback tolerance (1.6×), no new entries after
12:00; half size after 10:30 (full size before).

### Exit — index R-multiples (backtest ↔ live parity)

| Rule | Setting |
|------|---------|
| Stop | 1.5× ATR on NIFTY from entry (uncle point on underlying) |
| Partial | Book **50%** at **1R** on index; move stop to breakeven |
| Target | Exit remainder at **2R** on index |
| Square-off | 15:15 |
| Expiry day | Flat if still not in profit by 13:00 |

Live paper trading polls index + option LTP between bars so stops/targets can fire
intrabar (`stop_intrabar`, `target_intrabar`, etc.).

### Risk

| Rule | Setting |
|------|---------|
| Capital reference | ₹1,00,000 default |
| Risk per trade | **₹8,000** fixed (scales with `--capital`) |
| Deploy cap | 30% of equity per position |
| Max trades/day | 3 |
| Daily loss halt | ~**16%** of equity (2× fixed risk) |
| Options | ATM weekly, lot size **65**, Tuesday expiry |
| Costs (backtest) | 0.5% of premium per round trip |

### Live-only gates (not backtested)

Groww has no historical option OI, so these apply only in paper/live:

- **`--pcr`** — Put-Call Ratio sentiment (dead zone 0.7–1.0 blocks both sides)
- **`--writers`** — PCR + ATM OI dominance + OI “walls” (recommended; default in `run.sh`)

Blocked signals are logged to `reports/signal_shadow.csv` for shadow PnL tracking.

---

## How option P&L is modelled

- **Backtest:** signals on NIFTY index; premiums from Black-Scholes with VIX as IV;
  exits on **index 1R/2R** (same logic as paper trader).
- **Paper trader:** entries/exits priced at **real Groww option LTP**; index levels
  drive stop/target decisions.

Groww intraday history is limited (~3 months for 5-min bars), so **forward paper
trading is the main honest validation path**.

---

## Project layout

```
pitbull/
  config.py           # StrategyConfig / RiskConfig / OptionConfig
  presets.py          # default_config() — single strategy
  signals.py            # EMA + VWAP pullback signals
  exits.py              # shared index R exit rules
  backtest.py           # event-driven backtester
  paper_trader.py       # live paper engine (no real orders)
  risk.py, sizing.py, stops.py, fill_quality.py, shadow_signals.py
  session_summary.py    # one-line daily summary
  data_loader.py        # Groww fetch, CSV load, futures VWAP merge
  instruments.py, pcr.py, oi_writers.py, auth.py
scripts/
  run_backtest.py       # backtest from CSV or synthetic data
  fetch_data.py         # download NIFTY (+ optional VIX / futures VWAP)
  paper_trade.py        # paper trader CLI
  check_live_readiness.py
  analyze_futures_basis.py
run.sh                  # start / stop / logs / summary
reports/                # paper_trades.csv, logs, fill quality, shadow signals
tests/
```

---

## Setup

```bash
cd nifty-pitbull-algo
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # API_KEY + SECRET_KEY from Groww
```

Rotate credentials in the Groww developer portal if `.env` was ever exposed.

---

## Publish to GitHub (private, username + token)

Use a **Personal Access Token (PAT)** — not your GitHub account password.

### One-time: create a token

1. GitHub → **Settings** → **Developer settings** → **Personal access tokens** → **Tokens (classic)**  
   Or: [github.com/settings/tokens](https://github.com/settings/tokens)
2. **Generate new token (classic)**
3. Scopes: check **`repo`** (full control of private repositories)
4. Copy the token — you won’t see it again

### First push

Create an empty **private** repo on GitHub (no README / `.gitignore`), e.g.
`nifty-pitbull-algo`, then:

```bash
cd nifty-pitbull-algo

# HTTPS remote (no token in the URL — safer)
git remote add origin https://github.com/YOUR_USERNAME/nifty-pitbull-algo.git
# or switch an existing SSH remote:
# git remote set-url origin https://github.com/YOUR_USERNAME/nifty-pitbull-algo.git

git push -u origin main
```

When prompted:

| Prompt | Enter |
|--------|--------|
| **Username** | Your GitHub username |
| **Password** | Paste the **PAT** (not your login password) |

### Later pushes

```bash
git add -A
git commit -m "Describe your change"
git push
```

Git may cache credentials after the first successful push (depends on your
`credential.helper`).

### Do not commit secrets

These are already in `.gitignore` and must stay local:

- `.env` (Groww API keys)
- `.venv/`, `data_cache/`, `reports/*.csv`

Never put a PAT inside `git remote` URLs or commit it to the repo.

---

## Usage

### Backtest (no credentials)

```bash
python -m scripts.run_backtest --synthetic --days 120
```

### Backtest on real index data

```bash
# Index OHLC (+ optional VIX)
python -m scripts.fetch_data --groww-symbol NSE-NIFTY --interval 5 --days 60 \
  --with-vix --out data/nifty_5min.csv

# Closer to live VWAP (futures column merged into index CSV)
python -m scripts.fetch_data --days 60 --with-vix --with-futures-vwap \
  --out data/nifty_5min_futvwap.csv

python -m scripts.run_backtest --csv data/nifty_5min.csv
python -m scripts.run_backtest --csv data/nifty_5min.csv --capital 100000 \
  --save-trades reports/backtest_trades.csv
```

Optional tuning flags: `--adx`, `--atr-stop`, `--risk-inr`, `--capital`.

### Paper trading (live data, no real orders)

```bash
./run.sh start              # default: --writers (PCR + OI gate)
./run.sh status
./run.sh logs
./run.sh summary            # one-line daily summary
./run.sh restart            # after code changes
./run.sh stop
```

Direct CLI:

```bash
python -m scripts.paper_trade --check    # ATM CE/PE quotes
python -m scripts.paper_trade --once     # one bar, then exit
python -m scripts.paper_trade --writers   # full session loop
python -m scripts.paper_trade --summary  # daily one-liner
```

Readiness check (after enough paper trades):

```bash
python -m scripts.check_live_readiness
python -m scripts.check_live_readiness --summary
```

### Output files

| File | Contents |
|------|----------|
| `reports/paper_trades.csv` | Every paper entry/exit, PnL, equity |
| `reports/paper_session.log` | Session decisions |
| `reports/fill_quality.csv` | Index R vs premium R (`realized_multiple`) |
| `reports/signal_shadow.csv` | PCR/writer-blocked signals + shadow outcomes |
| `reports/daily_summary.log` | One-line end-of-day summary |

---

## Tests

```bash
pytest -q
```

---

## Recommended workflow

1. **Backtest** on 6–12 months of index CSV; check drawdown and trade count, not
   just return.
2. **Paper trade** with `--writers` for several weeks; review `fill_quality.csv`
   (is `realized_multiple` near 1.0?) and `paper_trades.csv`.
3. Use `check_live_readiness` only after **20+** full exits.
4. Consider live capital only if paper results are stable — smallest size first.

---

## Research notes

- Edge clusters in the **9:00–11:00** window; afternoon entries were dropped.
- Backtest on proxy session VWAP tends to show **more trades** than futures VWAP;
  live uses nearest NIFTY future VWAP when available.
- PCR/writer gate value is **unknown until paper data accumulates** (shadow log).
- Past backtest samples showed attractive returns on ~1Y index data, but **short
  history, modelled premiums, and regime change** mean treat all numbers as
  hypotheses until forward paper confirms them.

---

## Not built yet

- Real order placement via Groww
- Historical option premium series for backtest (beyond BS)
- Slippage model calibrated to live fills

---

## Disclaimer

Educational and research use only. Not investment advice. Derivatives trading
involves substantial risk of loss. You are solely responsible for any trades.

See **[`RUNBOOK.md`](RUNBOOK.md)** for the live paper-testing checklist.
