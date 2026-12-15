#!/bin/zsh
# Scheduled refresh of the country data store.
#   refresh.sh daily    all scrapers in parallel (markets, rates, macro, WGI, EPU, leaders, geo facts)
#   refresh.sh weekly   Wikipedia politics/geography text (serial: Wikipedia rate-limits parallel clients)
# Run by launchd (scripts/ops/launchd/*.plist). Output goes to data/logs/scheduled-<mode>.log.
set -u
REPO="${0:A:h:h:h}"
PY="$REPO/../venv/bin/python"
MODE="${1:-daily}"
LOG="$REPO/data/logs/scheduled-$MODE.log"
mkdir -p "$REPO/data/logs"
cd "$REPO" || exit 1
{
  echo "=== $(date '+%Y-%m-%d %H:%M:%S %Z') refresh $MODE"
  case "$MODE" in
    daily)  "$PY" -m country_data run-all --parallel 18 ;;
    weekly) echo "weekly: no jobs (Wikipedia text dropped 2026-12-07)" ;;
    *)      echo "unknown mode: $MODE"; exit 2 ;;
  esac
  rc=$?
  # tell a running viewer API to pick up new series (harmless if it is not running)
  curl -s -m 5 -X POST http://127.0.0.1:8000/api/reload >/dev/null 2>&1 || true
  echo "=== $(date '+%Y-%m-%d %H:%M:%S %Z') exit $rc"
  exit $rc
} >> "$LOG" 2>&1
