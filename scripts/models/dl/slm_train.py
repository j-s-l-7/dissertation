"""LoRA tool-call adapter on Qwen3 (CPU, fp32) and its evaluation (config/dl_prereg.toml [language_model]).

The system prompt (tool list, and few-shot examples where used) is identical in every prompt, so its key/value
cache is computed once by the frozen base model and reused: in training only the question and the tool call run
through the adapter, and evaluation does exactly the same. No peft: LoRA is a small wrapper on nn.Linear.

    ../dl-env/bin/python scripts/models/dl/slm_train.py time  --model Qwen3-0.6B --steps 20
    ../dl-env/bin/python scripts/models/dl/slm_train.py train --model Qwen3-0.6B
    ../dl-env/bin/python scripts/models/dl/slm_train.py eval  --model Qwen3-0.6B [--adapter data/curated/dl/slm/<model>/adapter.pt]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from slm_common import (DATA, ROOT, SLM_DIR, SYSTEM_COMPACT, compact_tools, parse_call, read_jsonl, score,  # noqa: E402
                        tool_specs)

TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
RANK, ALPHA, DROPOUT, LR, EPOCHS, BATCH = 16, 32, 0.05, 2e-4, 2, 8
EVAL_CAP = 200  # synthetic evaluation sets are capped at 200 questions each (fixed seed), fixed before any result
torch.set_num_threads(int(__import__("os").environ.get("SLM_THREADS", "4")))  # SLM_THREADS=8: every core


class LoRA(nn.Module):
    enabled = True  # switched off while the shared prefix is computed by the base model

    def __init__(self, base: nn.Linear):
        super().__init__()
        self.base = base
        self.a = nn.Parameter(torch.randn(RANK, base.in_features) / math.sqrt(base.in_features))
        self.b = nn.Parameter(torch.zeros(base.out_features, RANK))
        self.drop = nn.Dropout(DROPOUT)

    def forward(self, x):
        y = self.base(x)
        if LoRA.enabled:
            y = y + (self.drop(x) @ self.a.T @ self.b.T) * (ALPHA / RANK)
        return y


def add_lora(model) -> list[nn.Parameter]:
    for p in model.parameters():
        p.requires_grad_(False)
    for name, mod in list(model.named_modules()):
        for child, sub in list(mod.named_children()):
            if child in TARGETS and isinstance(sub, nn.Linear):
                setattr(mod, child, LoRA(sub))
    return [p for n, p in model.named_parameters() if p.requires_grad]


def lora_state(model) -> dict:
    return {n: p.detach().clone() for n, p in model.named_parameters() if p.requires_grad}


def load(model_name: str):
    from transformers import AutoModelForCausalLM, AutoTokenizer
    path = DATA / "models" / model_name
    tok = AutoTokenizer.from_pretrained(path)
    # eager attention, not PyTorch's default CPU sdpa kernel: with a cached prefix and a query longer than about 64
    # tokens that kernel returned a wrong forward value (loss 1.258 where eager and the math kernel give 0.165) and
    # NaN gradients, so every training step went to NaN (found 18 Dec 2026, torch 2.15, transformers 5.24)
    model = AutoModelForCausalLM.from_pretrained(path, dtype=torch.float32, attn_implementation="eager")
    model.eval()
    return tok, model


# ---------------------------------------------------------------- prompts

def openai_tools(specs):
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["input_schema"]}} for t in specs]


def call_text(gold: dict) -> str:
    return "<tool_call>\n" + json.dumps({"name": gold["name"], "arguments": gold["arguments"]}, ensure_ascii=False) + "\n</tool_call>"


def prefix_text(tok, condition: str, specs, shots: list[dict]) -> str:
    """Everything before the user's question, rendered by Qwen3's own template (thinking off)."""
    if condition in ("compact", "adapter"):
        msgs, tools = [{"role": "system", "content": SYSTEM_COMPACT.format(tools=compact_tools(specs))}], None
    else:
        msgs, tools = [], openai_tools(specs)
    if condition == "fewshot":
        for s in shots:
            msgs += [{"role": "user", "content": s["question"]}, {"role": "assistant", "content": call_text(s["gold"])}]
    probe = msgs + [{"role": "user", "content": "QQQ"}]
    full = tok.apply_chat_template(probe, tools=tools, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    return full[: full.index("<|im_start|>user\nQQQ")]


def suffix_text(question: str) -> str:
    return f"<|im_start|>user\n{question}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


@torch.no_grad()
def prefix_cache(model, tok, text: str):
    ids = tok(text, return_tensors="pt", add_special_tokens=False).input_ids
    LoRA.enabled = False
    out = model(input_ids=ids, use_cache=True)
    LoRA.enabled = True
    kv = [(l.keys, l.values) for l in out.past_key_values.layers]
    return ids.shape[1], kv


def batch_cache(model, kv, b: int):
    from transformers import DynamicCache
    return DynamicCache(ddp_cache_data=[(k.expand(b, -1, -1, -1), v.expand(b, -1, -1, -1)) for k, v in kv],
                        config=model.config)


# ---------------------------------------------------------------- training

def encode_train(tok, rows):
    out = []
    for r in rows:
        q = tok(suffix_text(r["question"]), add_special_tokens=False).input_ids
        a = tok(call_text(r["gold"]) + "<|im_end|>", add_special_tokens=False).input_ids
        out.append((q + a, [-100] * len(q) + a))
    return out


def step_loss(model, kv, plen, batch):
    L = max(len(x) for x, _ in batch)
    ids = torch.full((len(batch), L), 0, dtype=torch.long)
    lab = torch.full((len(batch), L), -100, dtype=torch.long)
    mask = torch.zeros((len(batch), L), dtype=torch.long)
    for i, (x, y) in enumerate(batch):
        ids[i, : len(x)], lab[i, : len(y)], mask[i, : len(x)] = torch.tensor(x), torch.tensor(y), 1
    att = torch.cat([torch.ones((len(batch), plen), dtype=torch.long), mask], 1)
    pos = (plen + torch.arange(L)).unsqueeze(0).expand(len(batch), -1)
    logits = model(input_ids=ids, attention_mask=att, position_ids=pos,
                   past_key_values=batch_cache(model, kv, len(batch)), use_cache=True).logits
    return nn.functional.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]), lab[:, 1:].reshape(-1), ignore_index=-100)


def train(model_name: str, max_steps: int | None = None, log=print) -> dict:
    tok, model = load(model_name)
    specs = tool_specs()
    params = add_lora(model)
    out = SLM_DIR / model_name
    out.mkdir(parents=True, exist_ok=True)
    plen, kv = prefix_cache(model, tok, prefix_text(tok, "adapter", specs, []))
    data = encode_train(tok, read_jsonl(SLM_DIR / "train.jsonl"))
    total = math.ceil(len(data) / BATCH) * EPOCHS if max_steps is None else max_steps
    opt = torch.optim.AdamW(params, lr=LR, weight_decay=0.0)
    warm = max(1, int(0.05 * total))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1, (s + 1) / warm) * max(0.0, 1 - s / total))
    ck = out / "checkpoint.pt"
    step, epoch_order = 0, []
    if ck.exists() and max_steps is None:
        st = torch.load(ck)
        for n, p in model.named_parameters():
            if n in st["lora"]:
                p.data.copy_(st["lora"][n])
        opt.load_state_dict(st["opt"]); sched.load_state_dict(st["sched"]); step = st["step"]
        log(f"resumed at step {step}")
    rng = random.Random(20261205)
    for _ in range(EPOCHS):
        o = list(range(len(data)))
        rng.shuffle(o)
        epoch_order += [o[i:i + BATCH] for i in range(0, len(o), BATCH)]
    model.train()
    t0, losses = time.time(), []
    while step < total:
        loss = step_loss(model, kv, plen, [data[i] for i in epoch_order[step]])
        opt.zero_grad(); loss.backward(); opt.step(); sched.step()
        step += 1
        losses.append(loss.item())
        if step % 10 == 0 or step == total:
            el = time.time() - t0
            log(f"{time.strftime('%H:%M')} step {step}/{total} loss {sum(losses[-10:]) / len(losses[-10:]):.4f} "
                f"({el / max(1, len(losses)):.1f} s/step)")
        if max_steps is None and (step % 50 == 0 or step == total):
            torch.save({"lora": lora_state(model), "opt": opt.state_dict(), "sched": sched.state_dict(), "step": step}, ck)
    per_step = (time.time() - t0) / max(1, len(losses))
    res = {"model": model_name, "steps": step, "seconds_per_step": per_step, "prefix_tokens": plen,
           "examples": len(data), "full_run_hours": per_step * math.ceil(len(data) / BATCH) * EPOCHS / 3600}
    if max_steps is None:
        torch.save(lora_state(model), out / "adapter.pt")
        (out / "train.json").write_text(json.dumps({**res, "losses": losses}, indent=1))
    log(json.dumps(res))
    return res


# ---------------------------------------------------------------- evaluation

@torch.no_grad()
def generate(model, tok, kv, plen, questions: list[str], max_new: int = 160, batch: int = 8) -> list[str]:
    """Greedy decoding after the cached prefix; suffixes left-padded, positions from the attention mask."""
    model.eval()
    eos = tok.convert_tokens_to_ids("<|im_end|>")
    outs = []
    for i in range(0, len(questions), batch):
        qs = [tok(suffix_text(q), add_special_tokens=False).input_ids for q in questions[i:i + batch]]
        b, L = len(qs), max(len(q) for q in qs)
        ids = torch.zeros((b, L), dtype=torch.long)
        m = torch.zeros((b, L), dtype=torch.long)
        for j, q in enumerate(qs):
            ids[j, L - len(q):], m[j, L - len(q):] = torch.tensor(q), 1
        cache = batch_cache(model, kv, b)
        att = torch.cat([torch.ones((b, plen), dtype=torch.long), m], 1)
        pos = plen + (m.cumsum(1) - 1).clamp(min=0)
        gen = [[] for _ in range(b)]
        done = torch.zeros(b, dtype=torch.bool)
        x = ids
        for _ in range(max_new):
            logits = model(input_ids=x, attention_mask=att, position_ids=pos, past_key_values=cache, use_cache=True).logits
            nxt = logits[:, -1].argmax(-1)
            for j in range(b):
                if not done[j]:
                    if nxt[j].item() == eos:
                        done[j] = True
                    else:
                        gen[j].append(nxt[j].item())
            if done.all():
                break
            x = nxt.unsqueeze(1)
            att = torch.cat([att, torch.ones((b, 1), dtype=torch.long)], 1)
            pos = pos[:, -1:] + 1
        outs += [tok.decode(g, skip_special_tokens=False) for g in gen]
    return outs


def eval_sets() -> dict[str, list[dict]]:
    sets = {"handwritten": read_jsonl(ROOT / "config" / "slm_handwritten.jsonl")}
    for k in ("eval_templates", "eval_entities"):
        rows = read_jsonl(SLM_DIR / f"{k}.jsonl")
        random.Random(7).shuffle(rows)
        sets[k] = rows[:EVAL_CAP]
    return sets


def evaluate(model_name: str, adapter: str | None, conditions: list[str], log=print, resume: bool = False) -> dict:
    """Score each condition on each evaluation set; results accumulate in eval.json. With `resume`, sets that already
    have a result there are skipped (a restarted run never redoes finished work)."""
    tok, model = load(model_name)
    specs = tool_specs()
    S = {t["name"]: t for t in specs}
    train_rows = read_jsonl(SLM_DIR / "train.jsonl")
    shots = [next(r for r in train_rows if r["gold"]["name"] == n) for n in ("search_series", "screen_companies", "country_pair_history")]
    if adapter:
        add_lora(model)
        st = torch.load(adapter)
        for n, p in model.named_parameters():
            if n in st:
                p.data.copy_(st[n])
    out_dir = SLM_DIR / model_name
    out_dir.mkdir(parents=True, exist_ok=True)
    res_path = out_dir / "eval.json"
    res = json.loads(res_path.read_text()) if res_path.exists() else {}
    sets = eval_sets()
    for cond in conditions:
        if cond == "adapter" and not adapter:
            continue
        todo = {n: r for n, r in sets.items() if not (resume and n in res.get(cond, {}))}
        if not todo:
            log(f"{time.strftime('%H:%M')} {model_name} {cond:8s} already scored on every set; skipped")
            continue
        LoRA.enabled = cond == "adapter"
        plen, kv = prefix_cache(model, tok, prefix_text(tok, cond, specs, shots))
        LoRA.enabled = cond == "adapter"
        c = model.config
        kv_bytes = c.num_hidden_layers * c.num_key_value_heads * getattr(c, "head_dim", c.hidden_size // c.num_attention_heads) * 2 * 4
        gen_batch = max(1, min(8, int(2e9 // (plen * kv_bytes))))  # batch copies of the prefix cache under ~2 GB
        for name, rows in todo.items():
            t0 = time.time()
            outs = generate(model, tok, kv, plen, [r["question"] for r in rows], batch=gen_batch)
            scored = [score(r["gold"], parse_call(o), S) for r, o in zip(rows, outs)]
            agg = {k: sum(s[k] for s in scored) / len(scored) for k in scored[0]}
            res.setdefault(cond, {})[name] = {"n": len(rows), "prefix_tokens": plen, **agg,
                                              "seconds": round(time.time() - t0)}
            (out_dir / f"outputs_{cond}_{name}.jsonl").write_text("".join(
                json.dumps({"question": r["question"], "gold": r["gold"], "output": o, "score": s}, ensure_ascii=False) + "\n"
                for r, o, s in zip(rows, outs, scored)))
            res_path.write_text(json.dumps(res, indent=1))
            log(f"{time.strftime('%H:%M')} {model_name} {cond:8s} {name:15s} full {agg['full']:.3f} name {agg['name']:.3f} "
                f"json {agg['json_valid']:.3f} ({time.time() - t0:.0f}s, prefix {plen} tokens)")
    LoRA.enabled = True
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["time", "train", "eval"])
    ap.add_argument("--model", default="Qwen3-0.6B")
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--adapter")
    ap.add_argument("--conditions", nargs="+", default=["full", "fewshot", "compact", "adapter"])
    ap.add_argument("--resume", action="store_true", help="eval: skip sets already scored in eval.json")
    a = ap.parse_args()
    lg = lambda m: print(m, flush=True)
    if a.action == "time":
        train(a.model, max_steps=a.steps, log=lg)
    elif a.action == "train":
        train(a.model, log=lg)
    else:
        evaluate(a.model, a.adapter, a.conditions, log=lg, resume=a.resume)
