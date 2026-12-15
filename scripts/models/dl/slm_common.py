"""Shared pieces of the tool-call fine-tune (config/dl_prereg.toml [language_model]): tool specs, the compact tool
list, a JSON-schema validator for the tool schemas' subset of JSON Schema, and the registered scoring rules.
Pure Python: imported by the data generator (venv) and by training/evaluation (dl-env)."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
SLM_DIR = DATA / "curated" / "dl" / "slm"
FREE_TEXT = {("search_series", "query"), ("screen_companies", "query")}  # scored by word overlap, not exactly


def tool_specs() -> list[dict]:
    """TOOL_SPECS from country_data/app/chat.py without importing it (chat.py imports the API stack)."""
    src = (ROOT / "country_data" / "app" / "chat.py").read_text()
    span = src[src.index("FACET_FIELDS = ["): src.index("class Tools")]  # plain literals: fields, metrics, specs
    ns: dict = {}
    exec(compile(span, "chat_specs", "exec"), {}, ns)  # noqa: S102 - our own source file
    return ns["TOOL_SPECS"]


def _brief(schema: dict) -> str:
    props, req = schema.get("properties", {}), set(schema.get("required", []))
    parts = []
    for k, v in props.items():
        t = v.get("type", "object")
        if "enum" in v:
            t = "|".join(map(str, v["enum"])) if len(v["enum"]) <= 4 else f"one of {len(v['enum'])} values"
        elif t == "array":
            t = "list"
        parts.append(f"{k}{'' if k in req else '?'}: {t}")
    return ", ".join(parts)


def compact_tools(specs: list[dict], max_desc: int = 70) -> str:
    """One line per tool: name(arguments; '?' marks optional): its description's first sentence, cut at a word
    boundary near `max_desc` characters. Shared by every prompt, so its key/value cache is computed once by the
    frozen base model (training and evaluation alike)."""
    lines = []
    for t in specs:
        first = t["description"].split(". ")[0].rstrip(".")
        if len(first) > max_desc:
            first = first[:max_desc].rsplit(" ", 1)[0] + "..."
        lines.append(f"- {t['name']}({_brief(t['input_schema'])}): {first}")
    return "\n".join(lines)


SYSTEM_COMPACT = ("You answer questions about a research data store by calling exactly one of these tools. "
                  "Reply with a single tool call in this format:\n<tool_call>\n{{\"name\": <tool-name>, "
                  "\"arguments\": <args-json-object>}}\n</tool_call>\nTools ('?' marks optional arguments):\n{tools}")


# ---------------------------------------------------------------- schema validation

def _type_ok(v, t) -> bool:
    if isinstance(t, list):
        return any(_type_ok(v, x) for x in t)
    return {"string": isinstance(v, str), "integer": isinstance(v, int) and not isinstance(v, bool),
            "number": isinstance(v, (int, float)) and not isinstance(v, bool), "boolean": isinstance(v, bool),
            "array": isinstance(v, list), "object": isinstance(v, dict), "null": v is None}.get(t, True)


def validate(value, schema: dict, path: str = "") -> list[str]:
    errs = []
    if "type" in schema and not _type_ok(value, schema["type"]):
        return [f"{path or 'arguments'}: expected {schema['type']}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in enum")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: above maximum")
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path}: too many items")
        for i, x in enumerate(value):
            errs += validate(x, schema.get("items", {}), f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}.{k}: missing")
        for k, x in value.items():
            if k not in props:
                if schema.get("additionalProperties") is False:
                    errs.append(f"{path}.{k}: not allowed")
                continue
            errs += validate(x, props[k], f"{path}.{k}")
    return errs


# ---------------------------------------------------------------- parsing and scoring

CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


def parse_call(text: str) -> dict | None:
    """The first <tool_call>{...}</tool_call> in the model output (Qwen3's native format), else the first JSON
    object with a 'name' key; None if nothing parses."""
    m = CALL.search(text)
    cands = [m.group(1)] if m else re.findall(r"\{.*\}", text, re.S)[:1]
    for c in cands:
        for loader in (json.loads, ast.literal_eval):
            try:
                d = loader(c)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(d, dict) and "name" in d:
                args = d.get("arguments", d.get("parameters", {}))
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:  # noqa: BLE001
                        args = None
                return {"name": d["name"], "arguments": args if isinstance(args, dict) else None}
    return None


def _norm(v):
    if isinstance(v, str):
        return v.strip().lower()
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, list):
        return sorted((json.dumps(_norm(x), sort_keys=True) for x in v))  # order of list items does not matter
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items() if x is not None}
    return v


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def value_match(tool: str, key: str, gold, pred) -> bool:
    if (tool, key) in FREE_TEXT and isinstance(gold, str) and isinstance(pred, str):
        a, b = _words(gold), _words(pred)
        return bool(a | b) and len(a & b) / len(a | b) >= 0.5  # Jaccard >= 0.5 on words
    if isinstance(gold, dict) and isinstance(pred, dict):  # nested filters/ranges: every gold key must match
        return all(k in pred and value_match(tool, f"{key}.{k}", gold[k], pred[k]) for k in gold)
    return _norm(gold) == _norm(pred)


def score(gold: dict, pred: dict | None, specs: dict[str, dict]) -> dict:
    """Registered rules: JSON validity; tool name exact; required arguments exact; optional arguments must match
    where the question states them (they are in gold); extra optional arguments allowed only if schema-valid."""
    out = {"json_valid": pred is not None and pred.get("arguments") is not None, "name": False,
           "required": False, "stated_optional": False, "schema_valid": False, "full": False}
    if not out["json_valid"]:
        return out
    out["name"] = pred["name"] == gold["name"]
    if not out["name"]:
        return out
    spec = specs[gold["name"]]["input_schema"]
    req = set(spec.get("required", []))
    g, p = gold["arguments"], pred["arguments"]
    out["required"] = all(k in p and value_match(gold["name"], k, g[k], p[k]) for k in req if k in g)
    out["stated_optional"] = all(k in p and value_match(gold["name"], k, g[k], p[k]) for k in g if k not in req)
    out["schema_valid"] = not validate(p, spec)
    out["full"] = out["required"] and out["stated_optional"] and out["schema_valid"]
    return out


def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]


def write_jsonl(p: Path, rows: list[dict]) -> None:
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
