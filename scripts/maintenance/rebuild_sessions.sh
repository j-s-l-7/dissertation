#!/bin/zsh
# Rebuild the markets whose price files held non-session rows (2026-12-04): monthly closes and stats (forced),
# characteristics (and portfolios), then the model panel. Usage: scripts/maintenance/rebuild_sessions.sh ISR HKG
cd "${0:A:h:h:h}" || exit 1
C=("$@")
PY=../venv/bin/python
echo "$(date '+%Y-%m-%d %H:%M') rebuild ${C[*]} start"
$PY -W ignore -c "
import sys; from country_data.equity import summaries as equity_build
equity_build.build('data', sys.argv[1:], force=True, log=lambda m: print(m, flush=True))" "${C[@]}" || exit 1
$PY -W ignore -m country_data equity characteristics --country "${C[@]}" || exit 1
$PY -W ignore -m country_data ml-panel --country "${C[@]}" || exit 1
echo "$(date '+%Y-%m-%d %H:%M') rebuild ${C[*]} done"
