#!/bin/zsh
# Macro tier (every World Bank economy outside the top-50 markets): World Bank, IMF, BIS bulk, uncertainty and JST
# series. Waits for the official lane of data_complete.sh, so one client at a time hits the World Bank and IMF.
# Log: data/logs/macro-tier.log
cd "${0:A:h:h:h}" || exit 1
PY=../venv/bin/python
LOG=data/logs/macro-tier.log
while pgrep -f "country_data fetch --layer political geographi[c]" >/dev/null; do sleep 120; done
TIER=($($PY -c "from country_data.core.universe import macro_tier; print(' '.join(e['iso3'] for e in macro_tier()))"))
echo "=== $(date '+%F %H:%M') macro tier: ${#TIER} economies" >> $LOG
$PY -m country_data fetch --layer political geographic macro macro_ext defence fin_cycle fx_eer uncertainty_q \
  uncertainty_m macro_longrun --country $TIER >> $LOG 2>&1
echo "=== $(date '+%F %H:%M') macro tier fetch exit $?" >> $LOG
curl -s -m 10 -X POST http://127.0.0.1:8000/api/reload >/dev/null 2>&1
