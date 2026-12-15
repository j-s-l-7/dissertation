#!/bin/zsh
# Phase 2 of the earnings-release text download: once the 4 workers on today's listed companies finish, the same
# 4 workers (same 8 req/s total under the SEC limit) take every remaining filer, incl. delisted and merged companies.
cd "${0:A:h:h:h}" || exit 1
while pgrep -f "earnings-docs" | grep -v $$ >/dev/null && pgrep -f "exchange earnings-docs" >/dev/null; do sleep 300; done
echo "$(date '+%Y-%m-%d %H:%M') phase 2 (all filers) starting" >> data/logs/earnings-docs.log
for w in 0 1 2 3; do
  nohup ../venv/bin/python -m country_data exchange earnings-docs --scope all --worker $w --workers 4 \
    >> data/logs/earnings-docs-all-w$w.log 2>&1 &
done
wait
echo "$(date '+%Y-%m-%d %H:%M') phase 2 done" >> data/logs/earnings-docs.log
