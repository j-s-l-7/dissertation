#!/bin/zsh
# Finishes a weekly company refresh that a shutdown cut short (2026-12-07: stopped at GBR LSE 1600/2590).
# Waits for the Yahoo lane (data_complete.sh) and the India history chain, so there is one Yahoo client and one
# writer of India's tables; 13F waits until the SEC earnings and 6-K downloads end (they use 9.5 of SEC's 10 req/s).
cd "${0:A:h:h:h}" || exit 1
PY=../venv/bin/python
W=data/logs/scheduled-weekly.log
while pgrep -f "scripts/chains/data_complet[e].sh" >/dev/null || pgrep -f "scripts/chains/india_history_chai[n].sh" >/dev/null; do sleep 300; done
echo "=== $(date '+%F %H:%M') weekly tail after the shutdown" >> $W
# Romania's Yahoo code (BVB) was added on 2026-12-08: probe it, list its companies, then refresh every market's prices
$PY -m country_data universe probe >> $W 2>&1 && $PY -m country_data equity universe --country ROU >> $W 2>&1
$PY -m country_data equity prices --pause 3 >> $W 2>&1
$PY -m country_data india >> $W 2>&1
# india rewrites India's lake price files: put the NSE 1994-2010 history back under them (splice is idempotent)
[[ -f data/curated/equity/exchange/IND/nse_1994_2010.parquet ]] && $PY -m country_data india-history splice >> $W 2>&1
$PY -m country_data equity build >> $W 2>&1
$PY -m country_data equity characteristics >> $W 2>&1
$PY -m country_data compounders >> $W 2>&1
$PY -m country_data bulk twse_margin >> $W 2>&1 && $PY -m country_data exchange twse-margin >> $W 2>&1
$PY -m country_data dyads download >> $W 2>&1 && $PY -m country_data dyads build >> $W 2>&1
$PY -m country_data atlas >> $W 2>&1
curl -s -m 10 -X POST http://127.0.0.1:8000/api/reload >/dev/null 2>&1
while pgrep -f "exchange earnings-doc[s]" >/dev/null || pgrep -f "exchange foreign-doc[s]" >/dev/null; do sleep 600; done
$PY -m country_data bulk sec_13f >> $W 2>&1 && $PY -m country_data exchange sec-13f >> $W 2>&1
echo "=== $(date '+%F %H:%M') weekly tail done" >> $W
