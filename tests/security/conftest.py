"""Fixtures for the security suite (B6).

Reuses the service fixtures (FakeClient + temp log dir + real release pointer)
so these tests stay CPU-only: no Ollama, no GPU, no sockets to 11434.
"""

from __future__ import annotations

# Re-export the shared service fixtures so they are visible to this package.
from tests.service.conftest import (  # noqa: F401
    TEXT,
    VALID_RESPONSE,
    app,
    client,
    fake_client,
    settings,
)
