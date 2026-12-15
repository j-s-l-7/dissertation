#!/bin/zsh
# After the NSE 1994-2010 download: build, splice under the lake's prices, then rebuild India's derived tables.
cd "$(dirname "$0")/../.." || exit 1
PY=../venv/bin/python
LOG=data/logs/nse-history.log
while pgrep -f "country_data india-histor[y] download" > /dev/null; do sleep 300; done
left=$($PY -c "from pathlib import Path; from country_data.equity import india_history as ih; print(ih.status(Path('data'))['left'])")
if (( left > 50 )); then  # the download stopped early (connection or a block): try once more, then go on
  $PY -m country_data india-history download >> $LOG 2>&1
fi
{ echo "=== $(date '+%F %H:%M') build + splice"
  $PY -m country_data india-history build && $PY -m country_data india-history splice \
  && $PY -m country_data equity build --country IND && $PY -m country_data equity characteristics --country IND
  echo "=== $(date '+%F %H:%M') India history chain exit $?"; } >> $LOG 2>&1
