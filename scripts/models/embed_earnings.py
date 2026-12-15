"""Sentence embeddings of US earnings releases (8-K Item 2.02/12 exhibits), for models that read numbers and text.

Run with the deep-learning environment (PyTorch lives there, not in the 3.14 venv):
  ../dl-env/bin/python scripts/models/embed_earnings.py [--limit N] [--threads 3] [--model sentence-transformers/all-MiniLM-L6-v2]

For each stored release: the EX-99 texts (press release first) are cut into ~200-word chunks (at most 24, i.e. the
first ~4,800 words: headline, highlights, commentary; long tables come later), embedded, and mean-pooled into one
vector; the first chunk (headline and highlights) is kept as a second vector. Vectors are L2-normalised float16.
Point in time: the text is usable from its SEC acceptance time (`accepted_et`, US Eastern) - a release after the
close informs the next trading day (`event_day`).
Look-ahead caveat: an encoder trained on text from after a release date may carry faint later knowledge. MiniLM
(all-MiniLM-L6-v2) was trained on data up to 2021; the static retrieval model is a 2025 release whose training
data runs later. Text results are split at each encoder's training cutoff to test for leakage, so the static model
leaves almost no clean pre-cutoff test window: treat its results as descriptive until the split is checked.
Writes data/curated/text/earnings_embeddings/part-NNNNN.parquet (resumable: accessions already embedded are skipped).
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2] / "data"
OUT_BASE = ROOT / "curated" / "text"
OUT = None  # set from the model name: earnings_embeddings_<model slug>
CHUNK_WORDS, MAX_CHUNKS = 200, 24


def doc_text(d: dict) -> str:
    ex = sorted(d.get("exhibits") or [], key=lambda e: (not str(e.get("type", "")).startswith("EX-99.1"), e.get("type", "")))
    t = "\n".join(e.get("text") or "" for e in ex)
    t = re.sub(r"\s+", " ", t)
    return t


def chunks(text: str, max_chunks: int = MAX_CHUNKS) -> list[str]:
    w = text.split(" ")
    return [" ".join(w[i:i + CHUNK_WORDS]) for i in range(0, min(len(w), CHUNK_WORDS * max_chunks), CHUNK_WORDS)] or [""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--model", default="sentence-transformers/all-MiniLM-L6-v2")
    ap.add_argument("--shard", type=int, default=5000)
    ap.add_argument("--max-chunks", type=int, default=MAX_CHUNKS, help="1 = headline chunk only")
    ap.add_argument("--dim", type=int, help="truncate vectors to this many dimensions (Matryoshka models)")
    a = ap.parse_args()
    global OUT
    if OUT is None:
        OUT = OUT_BASE / ("earnings_embeddings_" + a.model.split("/")[-1].replace(".", "-") + ("" if a.max_chunks == MAX_CHUNKS else f"_c{a.max_chunks}"))
    import torch
    # device="cpu" below: Metal is reported available on this Intel GPU but fails. Do not monkeypatch
    # torch.backends.mps.is_available: transformers expects the original (wrapped) function.
    torch.set_num_threads(a.threads)
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(a.model, device="cpu", truncate_dim=a.dim)
    OUT.mkdir(parents=True, exist_ok=True)
    done = set()
    for p in OUT.glob("part-*.parquet"):
        done |= set(pd.read_parquet(p, columns=["accession"])["accession"])
    files = sorted((ROOT / "raw" / "sec_earnings").glob("*/*.json.gz"))
    todo = [f for f in files if f.name[:-8] not in done]
    if a.limit:
        todo = todo[:a.limit]
    print(f"{len(files):,} stored releases, {len(done):,} embedded, {len(todo):,} to do", flush=True)
    part = len(list(OUT.glob("part-*.parquet")))
    rows, t0, n_chunks = [], time.time(), 0
    for i, f in enumerate(todo, 1):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            d = json.load(fh)
        text = doc_text(d)
        cs = chunks(text, a.max_chunks)
        n_chunks += len(cs)
        e = model.encode(cs, batch_size=32, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        mean = e.mean(axis=0)
        mean = mean / (np.linalg.norm(mean) or 1.0)
        rows.append({"cik": d.get("cik"), "accession": d.get("accession"), "symbol": d.get("symbol"),
                     "filed": d.get("filed"), "accepted_et": d.get("accepted_et"), "timing": d.get("timing"),
                     "event_day": d.get("event_day"), "n_words": len(text.split(" ")), "n_chunks": len(cs),
                     "emb_mean": mean.astype(np.float16).tolist(), "emb_head": e[0].astype(np.float16).tolist()})
        if len(rows) >= a.shard or i == len(todo):
            pd.DataFrame(rows).to_parquet(OUT / f"part-{part:05d}.parquet", index=False)
            part += 1
            rows = []
            el = time.time() - t0
            print(f"{i:,}/{len(todo):,} releases, {n_chunks:,} chunks, {n_chunks / el:.0f} chunks/s, "
                  f"{i / el * 3600:,.0f} releases/hour", flush=True)
    print(f"model {a.model}, {model.get_sentence_embedding_dimension()} dimensions -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
