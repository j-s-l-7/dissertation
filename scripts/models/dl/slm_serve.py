"""Resurrection AI's local model server: Qwen3 with the tool-call LoRA adapter, on this computer only (no API key).

It turns a question into one call to the store's read-only chat tools (country_data/app/chat.py), in Qwen3's native
<tool_call> format, using exactly the prompt the adapter was trained with (slm_train.prefix_text "adapter"); the
system prompt's key/value cache is computed once at start, so a question only runs its own tokens. The API
(country_data/app/local_chat.py) runs the call and writes the answer from the tool's result; this server never sees
the data.

    ../dl-env/bin/python scripts/models/dl/slm_serve.py [--model Qwen3-0.6B] [--adapter PATH] [--port 8765]

    GET  /health                  {"ok": true, "model": ..., "adapter": ..., "prefix_tokens": ...}
    POST /call {"question": "..."} {"output": raw text, "call": {"name", "arguments"} or null, "seconds": ...}

Binds 127.0.0.1 only; one request at a time (a CPU model gains nothing from parallel requests).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import torch  # noqa: E402

from slm_common import SLM_DIR, parse_call, tool_specs  # noqa: E402
from slm_train import LoRA, add_lora, generate, load, prefix_cache, prefix_text  # noqa: E402

torch.set_num_threads(int(os.environ.get("SLM_THREADS", "4")))


def default_adapter(model: str) -> Path | None:
    """The production adapter if trained (resurrection/adapter.pt), else the pre-registered one (adapter.pt)."""
    for p in (SLM_DIR / model / "resurrection" / "adapter.pt", SLM_DIR / model / "adapter.pt"):
        if p.exists():
            return p
    return None


class Model:
    def __init__(self, model: str, adapter: Path | None):
        self.model_name, self.adapter = model, adapter
        self.tok, self.model = load(model)
        specs = tool_specs()
        if adapter:
            add_lora(self.model)
            state = torch.load(adapter)
            for n, p in self.model.named_parameters():
                if n in state:
                    p.data.copy_(state[n])
            LoRA.enabled = True
        cond = "adapter" if adapter else "compact"  # without an adapter: the same compact prompt, base model
        self.plen, self.kv = prefix_cache(self.model, self.tok, prefix_text(self.tok, cond, specs, []))
        LoRA.enabled = bool(adapter)

    def call(self, question: str) -> dict:
        t0 = time.time()
        out = generate(self.model, self.tok, self.kv, self.plen, [question[:2000]], max_new=200, batch=1)[0]
        return {"output": out, "call": parse_call(out), "seconds": round(time.time() - t0, 2)}


def serve(m: Model, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            if self.path == "/health":
                self._send(200, {"ok": True, "model": m.model_name, "adapter": str(m.adapter) if m.adapter else None,
                                 "prefix_tokens": m.plen})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            if self.path != "/call":
                return self._send(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                q = str(body.get("question", "")).strip()
                if not q:
                    return self._send(400, {"error": "empty question"})
                self._send(200, m.call(q))
            except Exception as e:  # a model error must not stop the server
                self._send(500, {"error": f"{type(e).__name__}: {str(e)[:200]}"})

        def log_message(self, fmt, *args):  # quiet: one line per call is written by the caller
            pass

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen3-0.6B")
    ap.add_argument("--adapter")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    adapter = Path(a.adapter) if a.adapter else default_adapter(a.model)
    m = Model(a.model, adapter)
    print(f"Resurrection AI local model: {a.model}, adapter {adapter}, prefix {m.plen} tokens, "
          f"http://127.0.0.1:{a.port}", flush=True)
    serve(m, a.port)
