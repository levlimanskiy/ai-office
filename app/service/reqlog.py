"""Per-request structured log (PLAN.md §13).

One JSON object per request to stdout AND `logs/requests.jsonl`, restricted to
an allowlist of fields. Raw input text is never logged (only length + sha256);
`input_text` appears only when `LOG_INPUT_TEXT=true` is set explicitly.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ALLOWED_FIELDS = (
    "ts",
    "request_id",
    "route",
    "http_status",
    "status",
    "latency_ms",
    "release_id",
    "model_version",
    "model_name",
    "prompt_version",
    "input_chars",
    "input_sha256",
    "prompt_tokens",
    "completion_tokens",
    "llm_calls",
    "department",
    "doc_type",
    "needs_review",
    "review_reasons",
    "repaired",
    "truncated",
    "error_code",
    "document_id",
)


class RequestLog:
    def __init__(self, log_dir: Path) -> None:
        self._path = Path(log_dir) / "requests.jsonl"

    def emit(self, record: dict[str, Any]) -> None:
        allowed = ALLOWED_FIELDS + (("input_text",) if "input_text" in record else ())
        line = {k: record[k] for k in allowed if k in record}
        text = json.dumps(line, ensure_ascii=False)
        print(text, flush=True)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as f:
            f.write(text + "\n")
