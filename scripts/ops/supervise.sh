#!/bin/zsh
# Keeps the store working while the laptop is on (launchd needs Full Disk Access that is not granted):
#   - restarts the viewer API (port 8000) and the Next.js viewer (port 3000) if either stops answering
#   - once a day after 06:00: BIS/IMF bulk files, catalogue rows, country series refresh without Wikipedia/Wikidata
#     jobs, run gate (scripts/ops/run_gate.py: one retry 30 minutes later if a layer stored nothing or half as much as
#     last time), scorecard, coverage and quality scores, atlas, API reload
#   - writes data/logs/supervisor.heartbeat every loop (GET /api/ops reports its age; the viewer warns when stale)
#   - on Sundays after 07:00: company prices (Yahoo, one client), India from the latest Scraper lake snapshot,
#     company stats, characteristics, US compounders, TWSE margin days, country pairs (IMF trade monthly),
#     new 13F quarters, new European annual reports, atlas
# Start (survives closing the terminal):  nohup caffeinate -i scripts/ops/supervise.sh >/dev/null 2>&1 & disown
# Stop:                                   pkill -f scripts/ops/supervise.sh
# Log: data/logs/supervisor.log
set -u
REPO="${0:A:h:h:h}"
PY="$REPO/../venv/bin/python"
LOG="$REPO/data/logs/supervisor.log"
STATE="$REPO/data/logs/supervisor.state"
mkdir -p "$REPO/data/logs"
cd "$REPO" || exit 1
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; }
last() { grep "^$1=" "$STATE" 2>/dev/null | tail -1 | cut -d= -f2; }
mark() { echo "$1=$2" >> "$STATE"; }

log "supervisor started (pid $$)"
while true; do
  date +%s > "$REPO/data/logs/supervisor.heartbeat"
  # -f: an API that answers 500 (e.g. config files missing after a move) counts as down
  if ! curl -sf -m 10 http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    log "API not answering: starting it"
    pkill -f "country_data serve" 2>/dev/null
    nohup "$PY" -u -m country_data serve >> "$REPO/data/logs/api.log" 2>&1 &
    sleep 15
    pgrep -f "country_data serve" >/dev/null || log "API start failed: no process after 15 s (see data/logs/api.log)"
  fi
  if ! curl -s -m 15 -o /dev/null http://localhost:3000/ 2>/dev/null; then
    log "viewer not answering: starting it"
    (cd "$REPO/frontend" && nohup npm run dev >> "$REPO/data/logs/viewer.log" 2>&1 &)
    sleep 20
  fi
  today=$(date +%F); hour=$(date +%H); dow=$(date +%u)
  retry_after=$(last retry_after); retry_after=${retry_after:-0}
  if [[ "$hour" -ge 6 && "$(last daily)" != "$today" && $(date +%s) -ge $retry_after ]] \
      && ! pgrep -f "country_data run-all" >/dev/null; then
    log "daily refresh"
    mark daily "$today"
    since=$(date '+%Y-%m-%dT%H:%M')
    # bulk files first (BIS: only those newer at the BIS; IMF: about 40 all-country downloads), then the catalogue rows
    # they imply, so run-all reads current files and new keys
    # at most 2 hours: on 17 Dec 2026 a dead connection kept the IMF step retrying for 18 hours (perl's alarm, since
    # macOS has no `timeout`; the step is killed and the refresh goes on with the files already stored)
    perl -e 'alarm shift; exec @ARGV' 7200 "$PY" -m country_data bulk bis_refresh imf >> "$REPO/data/logs/scheduled-daily.log" 2>&1 \
      || log "bulk BIS/IMF step stopped or failed (2-hour limit); refresh continues with stored files"
    "$PY" -m country_data universe build >> "$REPO/data/logs/scheduled-daily.log" 2>&1
    # 6 at once, not 18: on a phone hotspot 18 parallel jobs exhausted its DNS (12,276 NameResolutionErrors on
    # 17 Dec 2026); with 6 the same refresh stored 18,554 series with no DNS error
    "$PY" -m country_data run-all --parallel 6 --no-wikipedia >> "$REPO/data/logs/scheduled-daily.log" 2>&1
    # did it store anything? (on 16 Dec 2026 a run with no internet stored nothing and only the logs showed it)
    if ! "$PY" scripts/ops/run_gate.py --since "$since" >> "$REPO/data/logs/scheduled-daily.log" 2>&1; then
      log "run gate failed: see data/curated/run_gate.json"
      if [[ "$(last daily_retry)" != "$today" ]]; then
        mark daily_retry "$today"; mark daily "retry"; mark retry_after $(( $(date +%s) + 1800 ))
        log "daily refresh will run again in 30 minutes (once)"
      fi
    fi
    "$PY" -m country_data scorecard >> "$REPO/data/logs/scheduled-daily.log" 2>&1
    "$PY" scripts/reports/track_c_score.py --json >> "$REPO/data/logs/scheduled-daily.log" 2>&1
    "$PY" scripts/reports/quality_score.py >> "$REPO/data/logs/scheduled-daily.log" 2>&1
    "$PY" -m country_data atlas >> "$REPO/data/logs/scheduled-daily.log" 2>&1
    curl -s -m 10 -X POST http://127.0.0.1:8000/api/reload >/dev/null 2>&1
    log "daily refresh done"
  fi
  if [[ "$dow" == "7" && "$hour" -ge 7 && "$(last weekly)" != "$today" ]] && ! pgrep -f "country_data equity prices" >/dev/null; then
    log "weekly company refresh"
    mark weekly "$today"
    W="$REPO/data/logs/scheduled-weekly.log"
    "$PY" -m country_data equity prices --pause 3 >> "$W" 2>&1
    "$PY" -m country_data india >> "$W" 2>&1
    # india rewrites India's lake price files: put the NSE 1994-2010 history back under them (idempotent)
    [[ -f "$REPO/data/curated/equity/exchange/IND/nse_1994_2010.parquet" ]] && "$PY" -m country_data india-history splice >> "$W" 2>&1
    "$PY" -m country_data equity build >> "$W" 2>&1
    "$PY" -m country_data equity characteristics >> "$W" 2>&1
    # Track C builds (country_data/bulk/macro_builds.py): breadth from the new characteristics, CFTC positioning, data
    # vintages (skips files under a week old), BIS flows (only when the BIS files changed); then their catalogue rows
    for job in breadth cot vintages bis_flows; do "$PY" -m country_data bulk "$job" >> "$W" 2>&1; done
    "$PY" -m country_data fetch --layer equity_breadth positioning bis_flows >> "$W" 2>&1
    "$PY" -m country_data compounders >> "$W" 2>&1
    "$PY" -m country_data bulk twse_margin >> "$W" 2>&1 && "$PY" -m country_data exchange twse-margin >> "$W" 2>&1
    "$PY" -m country_data dyads download >> "$W" 2>&1 && "$PY" -m country_data dyads build >> "$W" 2>&1
    "$PY" -m country_data bulk sec_13f >> "$W" 2>&1 && "$PY" -m country_data exchange sec-13f >> "$W" 2>&1
    # European annual reports added at filings.xbrl.org since the last look (some countries arrive in one batch, months late)
    "$PY" -m country_data bulk esef >> "$W" 2>&1 && "$PY" -m country_data esef >> "$W" 2>&1
    "$PY" -m country_data atlas >> "$W" 2>&1
    curl -s -m 10 -X POST http://127.0.0.1:8000/api/reload >/dev/null 2>&1
    log "weekly company refresh done"
  fi
  sleep 60
done
