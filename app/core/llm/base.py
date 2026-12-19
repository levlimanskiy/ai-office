from __future__ import annotations

from typing import NamedTuple, Protocol


class LiveLLMDisabledError(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


class LLMConnectionError(LLMError):
    pass


class LLMTimeoutError(LLMError):
    pass


class LLMHTTPError(LLMError):

    def __init__(self, status_code: int, body: str):
        super().__init__(f"Ollama HTTP {status_code}: {body[:200]}")
        self.status_code = status_code
        self.body = body


class LLMUsage(NamedTuple):
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int


class LLMClient(Protocol):
    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: dict | None = None,
        options: dict | None = None,
    ) -> tuple[str, LLMUsage]:
        ...
