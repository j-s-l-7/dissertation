#!/bin/zsh
# Non-US companies' 6-K reports from the SEC, once the connection is usable (50 KB/s twice in a row).
cd "$(dirname "$0")/../.." || exit 1
speed() { curl -s -o /dev/null --max-time 20 -w "%{speed_download}" "https://codeload.github.com/git/git/zip/refs/tags/v0.99" 2>/dev/null || echo 0; }
ok=0; while (( ok < 2 )); do sp=$(speed); (( ${sp%.*} >= 50000 )) && ok=$((ok + 1)) || ok=0; (( ok < 2 )) && sleep 300; done
until ../venv/bin/python -m country_data exchange foreign-docs >> data/logs/foreign-docs.log 2>&1; do sleep 600; done
