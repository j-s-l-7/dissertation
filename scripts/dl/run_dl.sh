#!/bin/zsh
# Deep-learning tier (config/dl_prereg.toml), one piece at a time so each has the CPU; then the tool-call adapter
# once the Qwen3 weights are fully downloaded. Each step logs to data/logs/dl-<piece>.log; rerunning skips finished steps.
cd "${0:A:h:h:h}" || exit 1
PY=../venv/bin/python; DL=../dl-env/bin/python; L=data/logs; O=data/curated/dl
while pgrep -f "ml_amend[8].sh" >/dev/null; do sleep 60; done            # amendment-8 run and its combine first
step() { echo "$(date '+%Y-%m-%d %H:%M') start $1" >> $L/dl-chain.log; }
done_() { echo "$(date '+%Y-%m-%d %H:%M') done $1 (exit $2)" >> $L/dl-chain.log; }
[ -f $O/seq/pred_nets.parquet ] || { step seq-nets; $DL -W ignore scripts/dl/seq_vol.py nets >> $L/dl-seq.log 2>&1; done_ seq-nets $?; }
[ -f $O/seq/metrics.json ] || { step seq-eval; $PY -W ignore scripts/dl/seq_vol.py eval >> $L/dl-seq.log 2>&1; done_ seq-eval $?; }
[ -f $O/country/graph_metrics.json ] || { step graph; $DL -W ignore scripts/dl/graph_ctry.py >> $L/dl-graph.log 2>&1; done_ graph $?; }
[ -f $O/country/alloc_metrics.json ] || { step alloc; $DL -W ignore scripts/dl/rl_alloc.py >> $L/dl-alloc.log 2>&1; done_ alloc $?; }
[ -f $O/pinn/vasicek.json ] || { step pinn; $DL -W ignore scripts/dl/pinn_vasicek.py >> $L/dl-pinn.log 2>&1; done_ pinn $?; }
# tool-call adapter: needs the complete 0.6B weights (the fetch script logs each finished file)
until grep -q "Qwen3-0.6B/tokenizer.json" $L/qwen-download.log && grep -q "Qwen3-0.6B/model.safetensors [0-9]" $L/qwen-download.log; do sleep 300; done
M=Qwen3-0.6B
[ -f $O/slm/$M/timing.log ] || { step slm-time; $DL -W ignore scripts/dl/slm_train.py time --model $M --steps 20 > $O/slm/$M.timing.log 2>&1; mkdir -p $O/slm/$M; mv $O/slm/$M.timing.log $O/slm/$M/timing.log; done_ slm-time $?; }
[ -f $O/slm/$M/adapter.pt ] || { step slm-train; $DL -W ignore scripts/dl/slm_train.py train --model $M >> $L/dl-slm.log 2>&1; done_ slm-train $?; }
[ -f $O/slm/$M/eval.json ] || { step slm-eval; $DL -W ignore scripts/dl/slm_train.py eval --model $M --adapter $O/slm/$M/adapter.pt >> $L/dl-slm.log 2>&1; done_ slm-eval $?; }
echo "$(date '+%Y-%m-%d %H:%M') chain finished" >> $L/dl-chain.log
