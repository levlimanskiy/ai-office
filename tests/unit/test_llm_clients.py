"""Tests for app/core/llm/* (PLAN.md §0.2 guardrails + §8 client contract).

OllamaClient is exercised with httpx.MockTransport — no real socket is opened.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.llm.base import (
    LiveLLMDisabledError,
    LLMConnectionError,
    LLMHTTPError,
    LLMTimeoutError,
)
from app.core.llm.fake_client import FakeClient
from app.core.llm.ollama_client import OllamaClient


def _client(handler, **kw) -> OllamaClient:
    # MockTransport opens no socket, so the live flag is safe to set here;
    # the autouse fixture unsets it again for the next test.
    import os
    os.environ["ALLOW_LIVE_LLM"] = "1"
    try:
        return OllamaClient(
            "qwen2.5:14b",
            base_url="http://localhost:11434",
            transport=httpx.MockTransport(handler),
            **kw,
        )
    finally:
        os.environ.pop("ALLOW_LIVE_LLM", None)


class TestGuardrail:
    def test_raises_without_flag(self, monkeypatch):
        monkeypatch.delenv("ALLOW_LIVE_LLM", raising=False)
        with pytest.raises(LiveLLMDisabledError):
            OllamaClient("qwen2.5:14b")

    def test_allows_with_flag(self, monkeypatch):
        monkeypatch.setenv("ALLOW_LIVE_LLM", "1")
        transport = httpx.MockTransport(lambda r: httpx.Response(200, json={}))
        c = OllamaClient("qwen2.5:14b", transport=transport)
        c.close()


class TestSuccess:
    def test_returns_content_and_usage(self):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["stream"] is False
            assert body["model"] == "qwen2.5:14b"
            assert body["messages"][0]["role"] == "system"
            assert body["messages"][1]["role"] == "user"
            return httpx.Response(
                200,
                json={
                    "message": {"role": "assistant", "content": '{"department":"accounting"}'},
                    "prompt_eval_count": 120,
                    "eval_count": 35,
                },
            )

        c = _client(handler)
        content, usage = c.complete(system="sys", user="doc")
        assert content == '{"department":"accounting"}'
        assert usage.prompt_tokens == 120
        assert usage.completion_tokens == 35
        assert usage.latency_ms >= 0
        c.close()

    def test_schema_passed_as_format(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(json.loads(request.content))
            return httpx.Response(
                200, json={"message": {"content": "{}"}, "prompt_eval_count": 1, "eval_count": 1}
            )

        schema = {"type": "object", "properties": {"department": {"type": "string"}}}
        c = _client(handler)
        c.complete(system="s", user="u", schema=schema, options={"temperature": 0})
        assert seen["format"] == schema
        assert seen["options"] == {"temperature": 0}
        c.close()

    def test_think_false_sent_when_set(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(json.loads(request.content))
            return httpx.Response(
                200, json={"message": {"content": "{}"}, "prompt_eval_count": 1, "eval_count": 1}
            )

        c = _client(handler, think=False)
        c.complete(system="s", user="u")
        assert seen["think"] is False
        c.close()

    def test_think_absent_when_unset(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(json.loads(request.content))
            return httpx.Response(
                200, json={"message": {"content": "{}"}, "prompt_eval_count": 1, "eval_count": 1}
            )

        c = _client(handler)
        c.complete(system="s", user="u")
        assert "think" not in seen
        c.close()


class TestErrorMapping:
    def test_connect_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        c = _client(handler)
        with pytest.raises(LLMConnectionError):
            c.complete(system="s", user="u")
        c.close()

    def test_timeout(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow")

        c = _client(handler)
        with pytest.raises(LLMTimeoutError):
            c.complete(system="s", user="u")
        c.close()

    def test_http_500(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="boom")

        c = _client(handler)
        with pytest.raises(LLMHTTPError) as ei:
            c.complete(system="s", user="u")
        assert ei.value.status_code == 500
        c.close()


class TestSizeVram:
    """A1: OllamaClient.size_vram_bytes() reads /api/ps (best-effort)."""

    def test_returns_size_vram_bytes(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/api/ps"
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5:14b", "size_vram": 10046000000}]},
            )

        c = _client(handler)
        assert c.size_vram_bytes() == 10046000000
        c.close()

    def test_model_not_loaded_returns_none(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"models": []})

        c = _client(handler)
        assert c.size_vram_bytes() is None
        c.close()

    def test_matching_model_without_size_vram_returns_none(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:14b"}]})

        c = _client(handler)
        assert c.size_vram_bytes() is None
        c.close()

    def test_non_200_returns_none(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="boom")

        c = _client(handler)
        assert c.size_vram_bytes() is None
        c.close()

    def test_invalid_json_returns_none(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="not json")

        c = _client(handler)
        assert c.size_vram_bytes() is None
        c.close()

    def test_connect_error_returns_none(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        c = _client(handler)
        assert c.size_vram_bytes() is None
        c.close()


class TestFakeClient:
    def test_returns_canned_string(self):
        f = FakeClient(response='{"department":"legal"}')
        content, usage = f.complete(system="s", user="u")
        assert content == '{"department":"legal"}'
        assert usage.prompt_tokens == 10

    def test_dict_serialized(self):
        f = FakeClient(response={"department": "hr"})
        content, _ = f.complete(system="s", user="u")
        assert json.loads(content)["department"] == "hr"

    def test_fail_raises(self):
        f = FakeClient(fail=LLMConnectionError("x"))
        with pytest.raises(LLMConnectionError):
            f.complete(system="s", user="u")

    def test_records_calls(self):
        f = FakeClient(response="{}")
        f.complete(system="s1", user="u1", schema={"a": 1})
        assert f.calls[0]["system"] == "s1"
        assert f.calls[0]["schema"] == {"a": 1}
