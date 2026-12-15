#!/bin/zsh
# SEC budget: 10 requests a second per machine (we use 9.5). While the 4 US earnings workers run (8/s) the 6-K job keeps
# 1.5/s; when they finish, the 6-K job gets the whole 9.5/s over 6 workers (13 days at 1.5/s -> about 2 days).
# Log: data/logs/foreign-docs.log (switch) and foreign-docs-w<N>.log (workers).
cd "${0:A:h:h:h}" || exit 1
PY=../venv/bin/python
while pgrep -f "exchange earnings-doc[s]" >/dev/null; do sleep 120; done
echo "$(date '+%F %H:%M') earnings workers done: 6-K moves to 6 workers sharing 9.5 req/s" >> data/logs/foreign-docs.log
pkill -f "scripts/chains/foreign_docs_chai[n].sh"; pkill -f "exchange foreign-doc[s]"; sleep 5
for w in 0 1 2 3 4 5; do
  ( until $PY -m country_data exchange foreign-docs --worker $w --workers 6 --rate 9.5 >> data/logs/foreign-docs-w$w.log 2>&1; do sleep 600; done ) &
done
wait
