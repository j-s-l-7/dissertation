#!/bin/zsh
# Dataset completion chain (2026-12-07): waits for a usable connection, then runs one lane per host in parallel.
#   yahoo     probe the top-50 candidates -> catalogue rows -> index/FX/ETF series -> company lists -> prices
#   official  World Bank, IMF, OECD, BIS, ECB series for the new markets (one request per indicator, all countries)
#   portwatch new countries' port data (ArcGIS), then their series
#   resume    the paused SEC earnings and ESEF downloads (SIGCONT)
# The NSE 1994-2010 download runs on its own (india-history). Models stay paused (user: data first).
# Log: data/logs/data-complete.log; one log per lane.
cd "$(dirname "$0")/../.." || exit 1
PY=../venv/bin/python
LOG=data/logs/data-complete.log
NEW=(ESP RUS THA MYS CHL TUR BEL POL NOR PHL AUT IRN QAT KWT KAZ DNK COL GRC MAR PER NZL NGA ROU PAK LUX FIN)
say() { print -r -- "$(date '+%Y-%m-%d %H:%M') $*" >> $LOG; }

# two bars: small resumable official requests start at 15 KB/s; SEC/ESEF resume and Yahoo wait for 50 KB/s,
# because those jobs turn timeouts into failed or missing entries
speed() { curl -s -o /dev/null --max-time 20 -w "%{speed_download}" "https://codeload.github.com/git/git/zip/refs/tags/v0.99" 2>/dev/null || echo 0; }
wait_for() {  # bytes/s, twice in a row, checked every 5 minutes
  local ok=0 sp
  while (( ok < 2 )); do
    sp=$(speed); (( ${sp%.*} >= $1 )) && ok=$((ok + 1)) || ok=0
    (( ok < 2 )) && sleep 300
  done
}

wait_for 15000
say "connection above 15 KB/s; starting official and PortWatch lanes"
$PY -m country_data fetch --layer political geographic macro macro_ext defence rates yields credit fx_bis fx_bis_monthly \
  fx_official --country $NEW > data/logs/dc-official.log 2>&1 &
OFFICIAL=$!
( PORTWATCH_MISSING_ONLY=1 $PY -m country_data bulk portwatch && \
  $PY -m country_data fetch --layer trade_ais --country $NEW ) > data/logs/dc-portwatch.log 2>&1 &
PORT=$!

wait_for 50000
say "connection above 50 KB/s; resuming SEC/ESEF downloads and starting the Yahoo lane"
for p in $(pgrep -f "country_data exchange earnings-doc[s]") $(pgrep -f "country_data bulk ese[f]"); do kill -CONT $p; done

( $PY -m country_data universe probe && $PY -m country_data fetch --layer indices_broad fx etf_country --country $NEW \
  && LISTED=($($PY -c "from country_data.equity import prices as equity; from country_data.core import universe; print(' '.join(m['iso3'] for m in universe.markets() if m['iso3'] in equity.EXCHANGES))")) \
  && (( ${#LISTED} )) && $PY -m country_data equity universe --country $LISTED \
  && $PY -m country_data equity prices --country $LISTED ) > data/logs/dc-yahoo.log 2>&1 &
YAHOO=$!

wait $OFFICIAL; say "official lane exit $?"
wait $PORT; say "portwatch lane exit $?"
wait $YAHOO; say "yahoo lane exit $?"
say "chain done"
