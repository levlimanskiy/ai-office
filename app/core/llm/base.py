"""LLM client contract and error types (PLAN.md §8, §0.2).

`LLMClient` is a Protocol with ONE method returning `(content: str, usage)`.
Implementations: `OllamaClient` (httpx → /api/chat) and `FakeClient` (tests/CI).

Error mapping is deterministic: transport/HTTP failures from Ollama are raised
as the typed exceptions below so pipelines can map them to review reasons.
"""

from __future__ import annotations

from typing import NamedTuple, Protocol


class LiveLLMDisabledError(RuntimeError):
    """Raised by OllamaClient.__init__ unless ALLOW_LIVE_LLM=1 (PLAN.md §0.2)."""


class LLMError(RuntimeError):
    """Base type for all LLM transport/protocol failures."""


class LLMConnectionError(LLMError):
    """Could not reach the Ollama server."""


class LLMTimeoutError(LLMError):
    """Connect or read timeout while calling Ollama."""


class LLMHTTPError(LLMError):
    """Ollama returned a non-200 status."""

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
        """Run one completion. Returns (raw content, usage). Raises LLMError."""
        ...
