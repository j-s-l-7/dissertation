"""Resurrection AI through OpenAI: one streamed Responses API call in the shape `chat.run_turn` drives.

Same tools, same loop as with Claude. Requests are sent with store=false, so OpenAI keeps no conversation to resume;
the history, including the model's opaque reasoning items, stays in this process and goes back unchanged.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from types import SimpleNamespace as NS
from typing import Any, Callable, Iterator

MODEL = "gpt-5.5"
URL = "https://api.openai.com/v1/responses"
EFFORT = "low"
MAX_TOKENS = 25000  # reasoning and answer together


class OpenAIError(RuntimeError):
    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


def to_input(messages: list) -> list[dict]:
    """The stored conversation as input items. An assistant turn carries the items the model returned."""
    out: list[dict] = []
    calls = set()  # a result whose call came from another provider is left out
    for m in messages:
        if isinstance(m["content"], str):
            out.append({"role": m["role"], "content": m["content"]})
            continue
        for b in m["content"]:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                if b["tool_use_id"] in calls:
                    out.append({"type": "function_call_output", "call_id": b["tool_use_id"], "output": b["content"]})
            elif (raw := getattr(b, "raw", None)) is not None:
                out.append(raw)
                calls.add(raw.get("call_id"))
    return out


def to_tools(specs: list[dict]) -> list[dict]:
    return [{"type": "function", "name": t["name"], "description": t["description"], "parameters": t["input_schema"],
             "strict": False} for t in specs]


def to_blocks(items: list[dict]) -> list[NS]:
    """Output items as the blocks `run_turn` reads; each keeps its original item for the next request."""
    out = []
    for it in items:
        if it.get("type") == "function_call":
            try:
                args = json.loads(it.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = None  # run_turn answers this call with an "invalid input" result
            out.append(NS(type="tool_use", id=it["call_id"], name=it["name"], input=args, raw=it))
        else:
            out.append(NS(type="text" if it.get("type") == "message" else "other", raw=it))
    return out


def _post(body: dict, key: str) -> Iterator[dict]:
    """The events of one streamed response."""
    req = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {key}", "Accept": "text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            for line in r:
                data = line.decode("utf-8").strip()
                if data.startswith("data:") and (data := data[5:].strip()) != "[DONE]":
                    yield json.loads(data)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise OpenAIError("OpenAI rejected the API key (401).", "bad_key") from None
        try:
            err = json.loads(e.read()).get("error") or {}
        except (ValueError, AttributeError):
            err = {}
        if e.code == 429:
            raise OpenAIError("OpenAI: no credit left on this account." if err.get("code") == "insufficient_quota"
                              else "Rate limited by OpenAI; try again in a minute.") from None
        raise OpenAIError(f"OpenAI error {e.code}: {str(err.get('message', ''))[:200]}") from None
    except (OSError, ValueError):
        raise OpenAIError("Lost the connection to OpenAI; ask again.") from None


def openai_step(key: str, tools: Any, system: str,
                post: Callable[[dict, str], Iterator[dict]] = _post) -> Callable[[list], Iterator[dict]]:
    defs = to_tools(tools.definitions())

    def step(messages: list) -> Iterator[dict]:
        body = {"model": MODEL, "instructions": system, "input": to_input(messages), "tools": defs, "stream": True,
                "store": False, "max_output_tokens": MAX_TOKENS, "reasoning": {"effort": EFFORT}}
        items, refused = [], False
        for ev in post(body, key):
            kind = ev.get("type")
            if kind == "response.output_text.delta":
                yield {"type": "text", "text": ev["delta"]}
            elif kind == "response.output_item.added":
                it = ev["item"]
                if it["type"] == "reasoning":
                    yield {"type": "status", "text": "Thinking"}
                elif it["type"] == "function_call":
                    yield {"type": "tool_start", "id": it["call_id"], "name": it["name"]}
            elif kind == "response.output_item.done":
                items.append(ev["item"])
                refused |= any(c.get("type") == "refusal" for c in ev["item"].get("content") or [])
            elif kind in ("response.completed", "response.incomplete"):
                blocks = to_blocks(items)
                uses = any(b.type == "tool_use" for b in blocks)
                stop = "refusal" if refused else "max_tokens" if kind.endswith("incomplete") else "tool_use" if uses else "end_turn"
                yield {"type": "_final", "message": NS(content=blocks, stop_reason=stop)}
                return
            elif kind in ("response.failed", "error"):
                err = (ev.get("response") or {}).get("error") or ev
                raise OpenAIError(f"OpenAI could not answer: {str(err.get('message', ''))[:200]}")
        raise OpenAIError("The answer from OpenAI was cut off; ask again.")
    return step
