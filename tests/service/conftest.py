"""Fixtures for service tests (PLAN.md §13: no Ollama, no GPU).

The app is built with an injected FakeClient and a temp log dir; the release
is the real one from releases/current.json (whatever is currently published).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.llm.fake_client import FakeClient
from app.service.config import Settings
from app.service.main import create_app

REPO = Path(__file__).resolve().parent.parent.parent


@pytest.fixture
def current_release_id() -> str:
    """The release_id currently in releases/current.json (no hardcoding)."""
    return json.loads(
        (REPO / "releases" / "current.json").read_text(encoding="utf-8")
    )["release_id"]

# Schema-valid V2 flat response; values are grounded in TEXT (verified).
VALID_RESPONSE = {
    "doc_type": "invoice",
    "department": "accounting",
    "document_number": "СЧ-1",
    "document_date": "01.01.2026",
    "deadline_date": "",
    "sender_name": "ООО Ромашка",
    "sender_inn": "",
    "recipient_name": "",
    "total_amount": "100,00",
    "currency": "RUB",
}

TEXT = (
    "Счёт на оплату № СЧ-1 от 01.01.2026. "
    "Поставщик: ООО Ромашка. Итого: 100,00 руб."
)


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient(response=VALID_RESPONSE)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        release_pointer=REPO / "releases" / "current.json",
        log_dir=tmp_path / "logs",
        llm_backend="fake",
        min_input_chars=15,
        max_input_chars=20000,
        max_body_bytes=256 * 1024,
        llm_max_queue_wait_s=0.5,
    )


@pytest.fixture
def app(settings, fake_client):
    return create_app(settings, client=fake_client)


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        yield c
