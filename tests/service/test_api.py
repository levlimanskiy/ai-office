"""API + security tests for the FastAPI service (PLAN.md §13, P8).

All LLM paths use FakeClient (conftest forces LLM_BACKEND=fake); no Ollama,
no GPU, no sockets to 11434 (tests/conftest.py guard).
"""

from __future__ import annotations

import json
from pathlib import Path

from app.core.llm.base import (
    LLMConnectionError,
    LLMHTTPError,
    LLMTimeoutError,
)
from app.core.llm.fake_client import FakeClient
from app.service.config import Settings
from app.service.main import create_app

from .conftest import TEXT, VALID_RESPONSE


def _log_lines(log_dir: Path) -> list[dict]:
    p = log_dir / "requests.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line]


class TestHealthVersionReady:
    def test_health_ok_without_llm(self, client, fake_client):
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}
        assert len(fake_client.calls) == 0  # liveness never calls the model

    def test_version_has_release_and_git_fields(self, client, current_release_id):
        r = client.get("/version")
        assert r.status_code == 200
        body = r.json()
        for field in (
            "release_id", "model_version", "mlflow_run_id", "run_key",
            "prompt_version", "schema_version", "model_name", "model_digest",
            "git_sha", "image_tag", "llm_backend",
        ):
            assert field in body, f"missing {field}"
        assert body["release_id"] == current_release_id
        assert body["llm_backend"] == "fake"

    def test_ready_with_fake_backend(self, client):
        r = client.get("/ready")
        assert r.status_code == 200
        assert r.json()["status"] == "ready"


class TestPredictSuccess:
    def test_response_shape(self, client, fake_client, current_release_id):
        r = client.post("/predict", json={"text": TEXT})
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {
            "request_id", "release", "doc_type", "department",
            "metadata", "needs_review", "review_reasons",
        }
        assert body["doc_type"] == "invoice"
        assert body["department"] == "accounting"
        assert body["needs_review"] is False
        assert body["metadata"]["document_number"] == "СЧ-1"
        assert body["release"]["release_id"] == current_release_id
        assert len(fake_client.calls) == 1

    def test_request_id_generated_and_echoed(self, client):
        r = client.post("/predict", json={"text": TEXT})
        body_rid = r.json()["request_id"]
        assert body_rid
        assert r.headers["X-Request-ID"] == body_rid

    def test_request_id_from_header(self, client):
        r = client.post(
            "/predict", json={"text": TEXT}, headers={"X-Request-ID": "rid-123"}
        )
        assert r.json()["request_id"] == "rid-123"
        assert r.headers["X-Request-ID"] == "rid-123"

    def test_invalid_header_falls_back_to_generated(self, client):
        r = client.post(
            "/predict", json={"text": TEXT}, headers={"X-Request-ID": "bad rid!!"}
        )
        assert r.status_code == 200
        assert r.json()["request_id"] != "bad rid!!"


class TestPredictValidation:
    """Error contract: correct code per situation, and the model is NOT called."""

    def test_empty_text(self, client, fake_client):
        r = client.post("/predict", json={"text": ""})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "empty_text"
        assert len(fake_client.calls) == 0

    def test_whitespace_only_text(self, client, fake_client):
        r = client.post("/predict", json={"text": "   \n\t  "})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "empty_text"
        assert len(fake_client.calls) == 0

    def test_text_too_short(self, client, fake_client):
        r = client.post("/predict", json={"text": "коротко"})  # 7 non-space chars
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "text_too_short"
        assert len(fake_client.calls) == 0

    def test_text_too_long(self, client, fake_client):
        r = client.post("/predict", json={"text": "а" * 20001})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "text_too_long"
        assert len(fake_client.calls) == 0

    def test_wrong_type(self, client, fake_client):
        r = client.post("/predict", json={"text": 123})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "empty_text"
        assert len(fake_client.calls) == 0

    def test_missing_text(self, client, fake_client):
        r = client.post("/predict", json={})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "empty_text"
        assert len(fake_client.calls) == 0

    def test_bad_document_id(self, client, fake_client):
        r = client.post("/predict", json={"text": TEXT, "document_id": "bad id!"})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "invalid_request"
        assert len(fake_client.calls) == 0

    def test_malformed_json(self, client, fake_client):
        r = client.post(
            "/predict", content=b"{not json", headers={"Content-Type": "application/json"}
        )
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "invalid_request"
        assert len(fake_client.calls) == 0

    def test_oversize_body_413(self, client, fake_client):
        body = json.dumps({"text": "а" * 300_000}).encode("utf-8")
        r = client.post(
            "/predict", content=body, headers={"Content-Type": "application/json"}
        )
        assert r.status_code == 413
        assert r.json()["error"]["code"] == "payload_too_large"
        assert len(fake_client.calls) == 0

    def test_error_body_shape(self, client):
        r = client.post("/predict", json={"text": ""})
        err = r.json()["error"]
        assert set(err) == {"code", "message", "request_id"}
        assert err["request_id"]  # present and non-empty
        assert "Traceback" not in r.text  # never a traceback


class TestProviderFailures:
    """FakeClient raises typed LLM errors -> mapped 5xx, JSON contract."""

    def _app_with_failure(self, settings, exc):
        return create_app(settings, client=FakeClient(fail=exc))

    def test_timeout_504(self, settings):
        from fastapi.testclient import TestClient

        app = self._app_with_failure(settings, LLMTimeoutError("read timeout"))
        with TestClient(app) as c:
            r = c.post("/predict", json={"text": TEXT})
        assert r.status_code == 504
        assert r.json()["error"]["code"] == "llm_timeout"
        assert "Traceback" not in r.text

    def test_unavailable_502(self, settings):
        from fastapi.testclient import TestClient

        app = self._app_with_failure(settings, LLMConnectionError("connection refused"))
        with TestClient(app) as c:
            r = c.post("/predict", json={"text": TEXT})
        assert r.status_code == 502
        assert r.json()["error"]["code"] == "llm_unavailable"
        assert "Traceback" not in r.text

    def test_model_missing_503(self, settings):
        from fastapi.testclient import TestClient

        app = self._app_with_failure(settings, LLMHTTPError(404, "model not found"))
        with TestClient(app) as c:
            r = c.post("/predict", json={"text": TEXT})
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "model_unavailable"

    def test_busy_when_queue_wait_exceeded(self, settings):
        import threading
        import time

        from fastapi.testclient import TestClient

        # A client that holds the single LLM slot for 2 s (> queue wait 0.5 s).
        slow = FakeClient(response=VALID_RESPONSE)
        real_complete = slow.complete

        def blocking_complete(**kwargs):
            time.sleep(2.0)
            return real_complete(**kwargs)

        slow.complete = blocking_complete

        app = create_app(settings, client=slow)
        with TestClient(app) as c:
            results: dict = {}

            def first():
                results["first"] = c.post("/predict", json={"text": TEXT})

            t = threading.Thread(target=first)
            t.start()
            time.sleep(0.3)  # request 1 now holds the semaphore
            r = c.post("/predict", json={"text": TEXT})
            t.join()
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "busy"
        assert r.headers.get("Retry-After") == "1"
        assert results["first"].status_code == 200


class TestStructuredLogging:
    def test_log_line_has_request_and_release(self, client, settings, current_release_id):
        r = client.post("/predict", json={"text": TEXT})
        lines = _log_lines(settings.log_dir)
        assert lines, "no request log lines written"
        line = lines[-1]
        assert line["request_id"] == r.json()["request_id"]
        assert line["release_id"] == current_release_id
        assert line["route"] == "/predict"
        assert line["http_status"] == 200
        assert line["latency_ms"] >= 0
        assert line["input_sha256"]
        assert line["input_chars"] == len(TEXT)
        assert line["department"] == "accounting"
        assert line["doc_type"] == "invoice"
        assert line["needs_review"] is False

    def test_log_never_contains_raw_text(self, client, settings):
        client.post("/predict", json={"text": TEXT})
        raw = (settings.log_dir / "requests.jsonl").read_text(encoding="utf-8")
        assert TEXT not in raw
        assert "СЧ-1" not in raw  # even extracted values stay out of the log
        assert "ООО Ромашка" not in raw

    def test_error_log_line_has_error_code(self, client, settings):
        client.post("/predict", json={"text": ""})
        line = _log_lines(settings.log_dir)[-1]
        assert line["error_code"] == "empty_text"
        assert line["http_status"] == 422
        assert line["status"] == "error"


class TestFeedback:
    def test_feedback_202_and_appended(self, client, settings):
        r = client.post(
            "/feedback",
            json={"request_id": "rid-1", "correct_department": "accounting"},
        )
        assert r.status_code == 202
        p = settings.log_dir / "feedback.jsonl"
        entry = json.loads(p.read_text(encoding="utf-8").splitlines()[-1])
        assert entry["request_id"] == "rid-1"
        assert entry["correct_department"] == "accounting"
        assert entry["correct_doc_type"] is None

    def test_feedback_requires_request_id(self, client):
        r = client.post("/feedback", json={"correct_department": "legal"})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "invalid_request"

    def test_feedback_rejects_bad_enum(self, client):
        r = client.post(
            "/feedback", json={"request_id": "rid-2", "correct_department": "nope"}
        )
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "invalid_request"


class TestReleaseLoading:
    def test_missing_pointer_fails_loudly(self, tmp_path):
        from app.service.release import ReleaseLoadError

        settings = Settings(release_pointer=tmp_path / "nope.json", log_dir=tmp_path)
        try:
            create_app(settings, client=FakeClient())
        except ReleaseLoadError as e:
            assert "release pointer not found" in str(e)
        else:
            raise AssertionError("expected ReleaseLoadError")

    def test_env_is_gitignored(self):
        import subprocess

        out = subprocess.run(
            ["git", "check-ignore", ".env"],
            capture_output=True, text=True,
        )
        assert out.returncode == 0, ".env must be gitignored"
