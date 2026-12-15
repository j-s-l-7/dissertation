#!/bin/zsh
# Waits for the model-ladder run to finish, then embeds the earnings releases (CPU-heavy, so not in parallel):
#   1. static embeddings of every release (up to 24 chunks, 256 dims)
#   2. MiniLM embeddings of each release's headline chunk
# Both are resumable; rerun later to pick up releases downloaded since.
cd "${0:A:h:h:h}" || exit 1
RUN="${1:-20261203-052331-13842f}"
while [ ! -f "data/curated/ml/runs/$RUN/metrics.json" ] && pgrep -f "ml_run.sh|country_data ml run" >/dev/null; do sleep 300; done
# metrics with the current evaluation code (net-of-cost figures, amendment 4)
../venv/bin/python -W ignore -m country_data ml evaluate --resume "$RUN" >> data/logs/ml-ladder-full.log 2>&1
echo "$(date '+%Y-%m-%d %H:%M') embeddings start" >> data/logs/embeddings.log
../dl-env/bin/python scripts/models/embed_earnings.py --model sentence-transformers/static-retrieval-mrl-en-v1 --dim 256 --threads 4 >> data/logs/embeddings.log 2>&1
../dl-env/bin/python scripts/models/embed_earnings.py --model sentence-transformers/all-MiniLM-L6-v2 --max-chunks 1 --threads 4 >> data/logs/embeddings.log 2>&1
echo "$(date '+%Y-%m-%d %H:%M') embeddings done" >> data/logs/embeddings.log
