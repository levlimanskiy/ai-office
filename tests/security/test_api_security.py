"""API security (B6): no raw text in request logs; oversized input rejected.

Complements tests/service/test_api.py with a stricter, allowlist-based check on
the request log and a positive control proving the `log_input_text` toggle is
what gates raw text (default off). All LLM paths use FakeClient; no Ollama.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.service.config import Settings
from app.service.main import create_app
from app.service.reqlog import ALLOWED_FIELDS

from .conftest import TEXT


def _log_lines(log_dir: Path) -> list[dict]:
    p = log_dir / "requests.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line]


class TestRequestLogNoRawText:
    def test_default_log_has_hash_and_length_but_no_text(self, client, settings):
        client.post("/predict", json={"text": TEXT})
        line = _log_lines(settings.log_dir)[-1]
        # Identifying signals are present...
        assert line["input_chars"] == len(TEXT)
        assert line["input_sha256"]
        # ...but the raw text is not.
        assert "input_text" not in line
        assert TEXT not in json.dumps(line, ensure_ascii=False)

    def test_log_line_stays_within_allowlist(self, client, settings):
        client.post("/predict", json={"text": TEXT})
        line = _log_lines(settings.log_dir)[-1]
        unexpected = set(line) - set(ALLOWED_FIELDS)
        assert not unexpected, f"log line has non-allowlisted fields: {unexpected}"

    def test_raw_text_only_when_explicitly_enabled(self, tmp_path):
        # Positive control: with LOG_INPUT_TEXT=true the text IS logged, which
        # proves the default (off) is what keeps it out.
        settings = Settings(
            release_pointer=Path("releases/current.json"),
            log_dir=tmp_path / "logs",
            llm_backend="fake",
            log_input_text=True,
        )
        from fastapi.testclient import TestClient

        app = create_app(settings)
        with TestClient(app) as c:
            c.post("/predict", json={"text": TEXT})
        line = _log_lines(settings.log_dir)[-1]
        assert line.get("input_text") == TEXT


class TestOversizedInputRejected:
    def test_text_over_max_input_chars_is_422(self, client, fake_client):
        r = client.post("/predict", json={"text": "а" * 25_000})  # > max_input_chars=20000
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "text_too_long"
        assert len(fake_client.calls) == 0  # model never called

    def test_oversize_body_is_413(self, client, fake_client):
        body = json.dumps({"text": "а" * 300_000}).encode("utf-8")
        r = client.post(
            "/predict", content=body, headers={"Content-Type": "application/json"}
        )
        assert r.status_code == 413
        assert r.json()["error"]["code"] == "payload_too_large"
        assert len(fake_client.calls) == 0

    def test_text_under_min_input_chars_is_422(self, client, fake_client):
        r = client.post("/predict", json={"text": "abc"})  # < min_input_chars=15
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "text_too_short"
        assert len(fake_client.calls) == 0
