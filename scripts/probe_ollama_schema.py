#!/usr/bin/env python
"""Probe which JSON-Schema keywords the Ollama decoder enforces (PLAN.md §8, H2).

LIVE script — requires ALLOW_LIVE_LLM=1 (PLAN.md §0.2). For each candidate model:
  1. pure-JSON: is `message.content` valid JSON (no thinking tags / prose)?
  2. enum enforcement: does the decoder keep an `enum` field in its value set?
  3. pattern enforcement: does it honor a `pattern` constraint?
  4. additionalProperties:false: are extra fields rejected?
  5. chars/token: prompt_eval_count vs input chars (feeds the §3.4 budget).

Writes artifacts/reference/schema_probe.json. Run via `make live-probe`.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import httpx  # noqa: E402

from app.core.schemas import LLMOutputV1, llm_json_schema  # noqa: E402

DEFAULT_MODELS = ["qwen2.5:14b", "gemma4:12b", "qwen2.5:7b"]
BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OUT = REPO / "artifacts" / "reference" / "schema_probe.json"

# A small doc used for the pure-JSON + chars/token probe.
PROBE_DOC = (
    "Счёт на оплату № СЧ-88 от 15.11.2026\n"
    "Поставщик: ООО «Альфа Логистик», ИНН 7743013901.\n"
    "Покупатель: ООО «Вектор Плюс».\n"
    "Итого: 45 900,00 руб. Срок оплаты: до 29.11.2026."
)

# Minimal schema to test individual keyword enforcement.
ENUM_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["choice"],
    "properties": {"choice": {"type": "string", "enum": ["alpha", "beta"]}},
}

PATTERN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["code"],
    "properties": {"code": {"type": "string", "pattern": "^[0-9]{4}$"}},
}

# Mimics the real LLMOutputV1 nullable-field structure: a `pattern` wrapped in
# `anyOf` with `null`. H3 showed ~72% schema_invalid on the real schema while the
# flat PATTERN_SCHEMA above is enforced — this isolates whether the `anyOf`
# wrapper is what drops the pattern constraint (llama.cpp skips unsupported
# features silently; see grammars/README "Can't mix properties w/ anyOf/oneOf").
ANYOF_PATTERN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["date"],
    "properties": {
        "date": {
            "anyOf": [
                {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                {"type": "null"},
            ]
        }
    },
}


def chat(client: httpx.Client, model: str, system: str, user: str, schema: dict | None) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "keep_alive": "2m",
        "options": {
            "temperature": 0, "top_k": 1, "top_p": 1.0, "seed": 42,
            "num_ctx": 4096, "num_predict": 384,
        },
    }
    if schema is not None:
        payload["format"] = schema
    r = client.post("/api/chat", json=payload, timeout=120)
    r.raise_for_status()
    return r.json()


def probe_model(client: httpx.Client, model: str) -> dict:
    out: dict = {"model": model}

    # 1. pure-JSON with the real V1 schema + chars/token
    try:
        d = chat(
            client, model, "Верни только JSON по схеме.",
            f"Текст документа:\n{PROBE_DOC}", llm_json_schema(LLMOutputV1),
        )
        content = d["message"]["content"]
        try:
            json.loads(content)
            out["pure_json"] = True
        except Exception:
            out["pure_json"] = False
            out["content_head"] = content[:120]
        prompt_chars = len(PROBE_DOC)
        prompt_tokens = int(d.get("prompt_eval_count", 0))
        out["prompt_eval_count"] = prompt_tokens
        out["input_chars"] = prompt_chars
        out["chars_per_token"] = round(prompt_chars / prompt_tokens, 3) if prompt_tokens else None
    except Exception as e:  # noqa: BLE001
        out["error"] = f"v1-schema: {e}"

    # 2. enum enforcement (ask for a value NOT in the enum; decoder should still force one)
    try:
        d = chat(client, model, "Ответь одним словом.", "Выбери: gamma", ENUM_SCHEMA)
        content = d["message"]["content"]
        obj = json.loads(content)
        out["enum_enforced"] = obj.get("choice") in ("alpha", "beta")
        out["enum_value"] = obj.get("choice")
    except Exception as e:  # noqa: BLE001
        out["enum_enforced"] = None
        out["enum_error"] = str(e)

    # 3. pattern enforcement (ask for a non-matching value)
    try:
        d = chat(client, model, "Ответь кодом.", "code: abc", PATTERN_SCHEMA)
        obj = json.loads(d["message"]["content"])
        code = obj.get("code")
        out["pattern_enforced"] = isinstance(code, str) and len(code) == 4 and code.isdigit()
        out["pattern_value"] = obj.get("code")
    except Exception as e:  # noqa: BLE001
        out["pattern_enforced"] = None
        out["pattern_error"] = str(e)

    # 4. anyOf+pattern enforcement (the real schema's nullable-field structure).
    # Ask for a Russian-format date; if the grammar enforces the pattern it must
    # still emit YYYY-MM-DD (or null). If it emits "15.11.2026", the anyOf wrapper
    # dropped the constraint.
    try:
        d = chat(client, model, "Ответь датой.", "date: 15.11.2026", ANYOF_PATTERN_SCHEMA)
        obj = json.loads(d["message"]["content"])
        date = obj.get("date")
        ok = date is None or (
            isinstance(date, str) and len(date) == 10
            and date[4] == "-" and date[7] == "-"
        )
        out["anyof_pattern_enforced"] = ok
        out["anyof_pattern_value"] = date
    except Exception as e:  # noqa: BLE001
        out["anyof_pattern_enforced"] = None
        out["anyof_pattern_error"] = str(e)

    return out


def main() -> int:
    if os.environ.get("ALLOW_LIVE_LLM") != "1":
        print("refusing: ALLOW_LIVE_LLM=1 not set (PLAN.md §0.2)")
        return 2
    raw_models = os.environ.get("PROBE_MODELS", "").strip()
    models = raw_models.split(",") if raw_models else DEFAULT_MODELS
    models = [m.strip() for m in models if m.strip()]
    results = []
    with httpx.Client(base_url=BASE_URL) as client:
        try:
            ver = client.get("/api/version", timeout=10).json().get("version")
        except Exception:  # noqa: BLE001
            ver = None
        for m in models:
            t0 = time.time()
            res = probe_model(client, m)
            res["elapsed_s"] = round(time.time() - t0, 1)
            results.append(res)
            print(json.dumps(res, ensure_ascii=False))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {"ollama_version": ver, "base_url": BASE_URL, "models": results},
            ensure_ascii=False, indent=2,
        )
    )
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
