"""FakeClient — deterministic LLMClient for tests/CI only (PLAN.md §0.2, §8).

Returns a canned content string (or JSON-serializable dict) and a fixed usage.
Optionally raises a configured exception to exercise error mapping. NEVER used
in a live release; the factory refuses it unless LLM_BACKEND=fake.
"""

from __future__ import annotations

import json

from .base import LLMError, LLMUsage


class FakeClient:
    def __init__(
        self,
        response: str | dict | None = None,
        *,
        usage: LLMUsage | None = None,
        fail: LLMError | None = None,
    ) -> None:
        self._response = response
        self._usage = usage or LLMUsage(prompt_tokens=10, completion_tokens=20, latency_ms=5)
        self._fail = fail
        # record calls for assertions
        self.calls: list[dict] = []

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: dict | None = None,
        options: dict | None = None,
    ) -> tuple[str, LLMUsage]:
        self.calls.append(
            {"system": system, "user": user, "schema": schema, "options": options}
        )
        if self._fail is not None:
            raise self._fail
        if self._response is None:
            return "{}", self._usage
        if isinstance(self._response, str):
            return self._response, self._usage
        return json.dumps(self._response, ensure_ascii=False), self._usage
