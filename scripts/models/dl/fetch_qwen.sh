#!/bin/zsh
# Fetches the Qwen3-0.6B base weights (Apache-2.0, official Hugging Face repo) into data/models, resumable. Each file is
# fetched until its size equals the size the server reports, then a "COMPLETE <model>/<file>" line is logged
# (scripts/models/dl/run_dl.sh waits for those lines). 1.7B is not fetched: at this connection's speed it would take days.
cd "${0:A:h:h:h:h}" || exit 1
M=Qwen3-0.6B; D=data/models/$M; mkdir -p $D
for F in tokenizer.json config.json generation_config.json tokenizer_config.json vocab.json merges.txt LICENSE model.safetensors; do
  URL="https://huggingface.co/Qwen/$M/resolve/main/$F"
  WANT=""
  until [ -n "$WANT" ]; do
    WANT=$(curl -sSI --connect-timeout 30 --max-time 120 "$URL" | tr -d '\r' | awk -F': ' 'tolower($1)=="x-linked-size"{print $2}')
    [ -z "$WANT" ] && WANT=$(curl -sSIL --connect-timeout 30 --max-time 120 "$URL" | tr -d '\r' | awk -F': ' 'tolower($1)=="content-length"{v=$2} END{print v}')
    [ -z "$WANT" ] && { echo "$(date +%H:%M) no size for $F yet"; sleep 60; }
  done
  until [ -f "$D/$F" ] && [ "$(stat -f %z "$D/$F")" = "$WANT" ]; do
    HAVE=$([ -f "$D/$F" ] && stat -f %z "$D/$F" || echo 0)
    [ "$HAVE" -gt "$WANT" ] && rm -f "$D/$F"
    curl -sS -L -C - --connect-timeout 30 --speed-limit 512 --speed-time 300 -o "$D/$F" "$URL" \
      || { echo "$(date +%H:%M) $F: $(stat -f %z "$D/$F" 2>/dev/null || echo 0) of $WANT bytes, retrying"; sleep 30; }
  done
  echo "$(date +%H:%M) COMPLETE $M/$F $WANT bytes"
done
echo "$(date +%H:%M) COMPLETE $M all"
