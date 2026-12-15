#!/bin/zsh
# After amendment 7 (2026-12-04): canaries -> smoke run (USA+ISR, 2009-2010) -> gate -> full corrected run (resumable).
cd "${0:A:h:h:h}" || exit 1
PY=../venv/bin/python
LOG=data/logs/ml-amend7.log
echo "$(date '+%Y-%m-%d %H:%M') canaries" >> $LOG
$PY -W ignore -m country_data ml canaries >> $LOG 2>&1 || { echo "STOP: canaries failed" >> $LOG; exit 1; }
SMOKE="$(date +%Y%m%d-%H%M%S)-smoke7"
echo "$(date '+%Y-%m-%d %H:%M') smoke run $SMOKE" >> $LOG
$PY -W ignore -m country_data ml run --resume "$SMOKE" --markets USA ISR --years 2009 2010 --models zero ols3 enet lgbm --threads 3 >> $LOG 2>&1 \
  || { echo "STOP: smoke run failed" >> $LOG; exit 1; }
$PY -W ignore - "$SMOKE" >> $LOG 2>&1 <<'PYEOF' || { echo "STOP: smoke gate failed" >> data/logs/ml-amend7.log; exit 1; }
import json, sys
run = sys.argv[1]
t = [json.loads(l) for l in open("data/curated/ml/trials.jsonl") if f'"{run}"' in l]
best = {}  # LightGBM logs every candidate; the one used each year is the best validation IC
for r in t:
    if r["model"] == "lgbm" and (r["test_year"] not in best or r["val_rank_ic"] > best[r["test_year"]]["val_rank_ic"]):
        best[r["test_year"]] = r
trees = [r["params"].get("trees", 0) for r in best.values()]
m = json.load(open(f"data/curated/ml/runs/{run}/metrics.json"))
enet_ic = m["enet"]["pooled"]["rank_ic"].get("mean", float("nan"))
print(f"gate: lgbm chosen trees {trees}, enet pooled rank IC {enet_ic:+.4f}")
sys.exit(0 if trees and min(trees) > 1 and enet_ic > 0 else 1)
PYEOF
FULL="$(date +%Y%m%d-%H%M%S)-amend7"
echo "$(date '+%Y-%m-%d %H:%M') full run $FULL" >> $LOG
echo "$FULL" > data/curated/ml/runs/.latest_amend7
scripts/models/ml_run.sh "$FULL"
echo "$(date '+%Y-%m-%d %H:%M') full run finished: $(ls data/curated/ml/runs/$FULL/metrics.json 2>/dev/null || echo 'no metrics')" >> $LOG
