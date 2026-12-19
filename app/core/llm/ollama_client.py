from __future__ import annotations

import os
import time

import httpx

from .base import (
    LiveLLMDisabledError,
    LLMConnectionError,
    LLMError,  # noqa: F401  (реэкспорт для вызывающих)
    LLMHTTPError,
    LLMTimeoutError,
    LLMUsage,
)

DEFAULT_BASE_URL = "http://localhost:11434"


class OllamaClient:
    def __init__(
        self,
        model: str,
        base_url: str | None = None,
        *,
        connect_s: float = 3.0,
        request_s: float = 90.0,
        think: bool | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if os.environ.get("ALLOW_LIVE_LLM") != "1":
            raise LiveLLMDisabledError(
                "Live LLM disabled. Set ALLOW_LIVE_LLM=1 in the operator's "
                "shell to enable live inference."
            )
        self._model = model
        self._think = think
        self._client = httpx.Client(
            base_url=base_url or DEFAULT_BASE_URL,
            timeout=httpx.Timeout(request_s, connect=connect_s),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> OllamaClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def size_vram_bytes(self) -> int | None:
        try:
            resp = self._client.get("/api/ps")
            if resp.status_code != 200:
                return None
            for m in resp.json().get("models", []):
                if m.get("name", "").startswith(self._model):
                    sv = m.get("size_vram")
                    return int(sv) if isinstance(sv, (int, float)) else None
        except Exception:  # noqa: BLE001 — best-effort, не роняет запуск
            return None
        return None

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: dict | None = None,
        options: dict | None = None,
    ) -> tuple[str, LLMUsage]:
        payload: dict = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "keep_alive": "2m",
            "options": options or {},
        }
        if self._think is not None:
            payload["think"] = self._think
        if schema is not None:
            payload["format"] = schema

        t0 = time.perf_counter()
        try:
            resp = self._client.post("/api/chat", json=payload)
        except httpx.ConnectError as e:
            raise LLMConnectionError(str(e)) from e
        except httpx.TimeoutException as e:
            raise LLMTimeoutError(str(e)) from e
        latency_ms = int((time.perf_counter() - t0) * 1000)

        if resp.status_code != 200:
            raise LLMHTTPError(resp.status_code, resp.text)

        data = resp.json()
        content = data["message"]["content"]
        usage = LLMUsage(
            prompt_tokens=int(data.get("prompt_eval_count", 0)),
            completion_tokens=int(data.get("eval_count", 0)),
            latency_ms=latency_ms,
        )
        return content, usage
