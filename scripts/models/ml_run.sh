#!/bin/zsh
# Runs (or continues) a model-ladder run until its metrics.json exists; resumes after an outside kill (e.g. memory
# pressure), keeping finished test years. Usage: scripts/models/ml_run.sh <run_id> [extra args]
cd "${0:A:h:h:h}" || exit 1
RUN="$1"; shift
for attempt in 1 2 3 4 5; do
  [ -f "data/curated/ml/runs/$RUN/metrics.json" ] && break
  echo "$(date '+%Y-%m-%d %H:%M') attempt $attempt for $RUN" >> data/logs/ml-ladder-full.log
  ../venv/bin/python -W ignore -m country_data ml run --resume "$RUN" --threads 3 "$@" >> data/logs/ml-ladder-full.log 2>&1
  sleep 30
done
