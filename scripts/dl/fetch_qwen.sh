#!/bin/zsh
# Fetches the Qwen3 base weights (Apache-2.0, official Hugging Face repos) into data/models, resumable.
cd "${0:A:h:h:h}" || exit 1
for M in Qwen3-0.6B Qwen3-1.7B; do
  D=data/models/$M; mkdir -p $D
  if [ $M = Qwen3-0.6B ]; then FILES=(model.safetensors tokenizer.json config.json generation_config.json tokenizer_config.json vocab.json merges.txt LICENSE)
  else FILES=(model-00001-of-00002.safetensors model-00002-of-00002.safetensors model.safetensors.index.json tokenizer.json config.json generation_config.json tokenizer_config.json vocab.json merges.txt LICENSE); fi
  for F in $FILES; do
    for i in 1 2 3 4 5 6 7 8; do
      curl -sS -L --fail -C - --retry 5 --retry-delay 10 --connect-timeout 30 -o "$D/$F" "https://huggingface.co/Qwen/$M/resolve/main/$F" && break
      echo "$(date +%H:%M) retry $i $M/$F"; sleep 20
    done
    echo "$(date +%H:%M) $M/$F $(stat -f %z "$D/$F") bytes"
  done
done
echo "$(date +%H:%M) all done"
