from __future__ import annotations

import os
import socket

import pytest


def pytest_configure(config):  # noqa: ARG001 - pytest hook signature
    os.environ.setdefault("LLM_BACKEND", "fake")
    os.environ.pop("ALLOW_LIVE_LLM", None)


@pytest.fixture(autouse=True)
def _no_live_ollama(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "fake")
    monkeypatch.delenv("ALLOW_LIVE_LLM", raising=False)

    real_connect = socket.socket.connect

    def guard(self, address, *args, **kwargs):
        if isinstance(address, tuple) and len(address) == 2 and address[1] == 11434:
            raise AssertionError(
                "test attempted a live Ollama connection (port 11434) — forbidden"
            )
        return real_connect(self, address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guard)
    yield
