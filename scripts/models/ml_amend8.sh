#!/bin/zsh
# Amendment 8 (2026-12-05): follow-up variants on all markets and test years, then evaluated with the registered
# models of the corrected run (rank averages included). Resumable: rerun with the same id from data/curated/ml/runs/.latest_amend8.
cd "${0:A:h:h:h}" || exit 1
PY=../venv/bin/python
LOG=data/logs/ml-amend8.log
BASE=20261204-215000-amend7
RUN="${1:-$(cat data/curated/ml/runs/.latest_amend8 2>/dev/null || echo "$(date +%Y%m%d-%H%M%S)-amend8")}"
echo "$RUN" > data/curated/ml/runs/.latest_amend8
echo "$(date '+%Y-%m-%d %H:%M') full follow-up run $RUN (base $BASE)" >> $LOG
$PY -W ignore -m country_data ml run --resume "$RUN" --models zero lgbm_huber enet_stock lgbm_stock --threads 3 >> $LOG 2>&1 \
  || { echo "STOP: follow-up run failed" >> $LOG; exit 1; }
$PY -W ignore -m country_data ml combine --base "$BASE" --resume "$RUN" >> $LOG 2>&1 || { echo "STOP: combine failed" >> $LOG; exit 1; }
echo "$(date '+%Y-%m-%d %H:%M') done: data/curated/ml/runs/$RUN/metrics_combined.json" >> $LOG
