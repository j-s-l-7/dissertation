#!/bin/zsh
# Deep-learning tier (config/dl_prereg.toml), one piece at a time so each has the CPU; then the tool-call adapter
# once the Qwen3-0.6B weights are complete. Logs: data/logs/dl-<piece>.log and dl-chain.log. Rerun to resume: finished
# steps (their output files) are skipped; a step interrupted midway starts again.
cd "${0:A:h:h:h:h}" || exit 1
PY=../venv/bin/python; DL=../dl-env/bin/python; L=data/logs; O=data/curated/dl; M=Qwen3-0.6B
while pgrep -f "ml_amend[8].sh" >/dev/null || pgrep -f "seq_vol.py net[s]" >/dev/null; do sleep 60; done
step() { echo "$(date '+%Y-%m-%d %H:%M') start $1" >> $L/dl-chain.log; }
fin() { echo "$(date '+%Y-%m-%d %H:%M') done $1 (exit $2)" >> $L/dl-chain.log; }
[ -f $O/seq/pred_nets.parquet ] || { step seq-nets; $DL -W ignore scripts/models/dl/seq_vol.py nets >> $L/dl-seq.log 2>&1; fin seq-nets $?; }
[ -f $O/seq/metrics.json ] || { step seq-eval; $PY -W ignore scripts/models/dl/seq_vol.py eval >> $L/dl-seq.log 2>&1; fin seq-eval $?; }
[ -f $O/country/graph_metrics.json ] || { step graph; $DL -W ignore scripts/models/dl/graph_ctry.py >> $L/dl-graph.log 2>&1; fin graph $?; }
[ -f $O/country/alloc_metrics.json ] || { step alloc; $DL -W ignore scripts/models/dl/rl_alloc.py >> $L/dl-alloc.log 2>&1; fin alloc $?; }
[ -f $O/pinn/vasicek.json ] || { step pinn; $DL -W ignore scripts/models/dl/pinn_vasicek.py >> $L/dl-pinn.log 2>&1; fin pinn $?; }
until grep -q "COMPLETE $M all" $L/qwen-download.log; do sleep 300; done   # every file at the size the server reports
mkdir -p $O/slm/$M
[ -f $O/slm/$M/timing.json ] || { step slm-time; $DL -W ignore scripts/models/dl/slm_train.py time --model $M --steps 20 >> $L/dl-slm.log 2>&1 && grep '"seconds_per_step"' $L/dl-slm.log | tail -1 > $O/slm/$M/timing.json; fin slm-time $?; }
[ -f $O/slm/$M/adapter.pt ] || { step slm-train; $DL -W ignore scripts/models/dl/slm_train.py train --model $M >> $L/dl-slm.log 2>&1; fin slm-train $?; }
[ -f $O/slm/$M/eval.json ] || { step slm-eval; $DL -W ignore scripts/models/dl/slm_train.py eval --model $M --adapter $O/slm/$M/adapter.pt >> $L/dl-slm.log 2>&1; fin slm-eval $?; }
echo "$(date '+%Y-%m-%d %H:%M') chain finished" >> $L/dl-chain.log
