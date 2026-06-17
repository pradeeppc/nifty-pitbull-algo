#!/usr/bin/env bash
#
# Control the Pit Bull paper trader.
#
#   ./run.sh start      # start trader (default: --writers)
#   ./run.sh stop
#   ./run.sh restart
#   ./run.sh status
#   ./run.sh logs       # follow trader log (Ctrl-C quits tail only)
#
# Override trader flags:
#   ./run.sh restart --writers
#
set -euo pipefail

cd "$(dirname "$0")"

VENV_PY=".venv/bin/python"
REPORTS="reports"
TRADER_LOG="$REPORTS/paper_session.log"
TRADER_PAT="scripts.paper_trade"
DEFAULT_TRADER_ARGS="--writers"

mkdir -p "$REPORTS"

_pids() { pgrep -f "$1" | paste -sd' ' -; }

is_running() { [[ -n "$(_pids "$1")" ]]; }

start_trader() {
    local args="$*"
    [[ -z "$args" ]] && args="$DEFAULT_TRADER_ARGS"
    if is_running "$TRADER_PAT"; then
        echo "trader already running (PID $(_pids "$TRADER_PAT")) - skipping"
        return
    fi
    setsid "$VENV_PY" -m scripts.paper_trade $args > "$TRADER_LOG" 2>&1 < /dev/null &
    disown || true
    sleep 1
    echo "trader started (PID $(_pids "$TRADER_PAT")) args: $args"
}

stop_trader() {
    if is_running "$TRADER_PAT"; then
        pkill -f "$TRADER_PAT" || true
        sleep 1
        is_running "$TRADER_PAT" && { pkill -9 -f "$TRADER_PAT" || true; sleep 1; }
        echo "trader stopped"
    else
        echo "trader not running"
    fi
}

case "${1:-}" in
    start)
        shift || true
        start_trader "$@"
        ;;
    stop)
        stop_trader
        ;;
    restart)
        shift || true
        stop_trader
        start_trader "$@"
        ;;
    status)
        if is_running "$TRADER_PAT"; then
            echo "trader: RUNNING (PID $(_pids "$TRADER_PAT"))"
        else
            echo "trader: stopped"
        fi
        ;;
    logs)
        echo "Following $TRADER_LOG (Ctrl-C to stop watching; trader keeps running)"
        tail -n 30 -f "$TRADER_LOG"
        ;;
    summary)
        "$VENV_PY" -m scripts.check_live_readiness --summary
        ;;
    *)
        echo "Usage: ./run.sh {start|stop|restart|status|logs|summary} [trader flags...]"
        echo "  e.g. ./run.sh start"
        echo "       ./run.sh restart --writers"
        exit 1
        ;;
esac
