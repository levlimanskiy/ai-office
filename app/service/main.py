"""FastAPI service (PLAN.md §13, P8).

Routes:
  POST /predict   — route + extract one document (result + request_id + release)
  GET  /health    — liveness only; never calls Ollama
  GET  /ready     — Ollama reachable, model present, digest matches the release
  GET  /version   — release identity (release_id, model, versions, git_sha, ...)
  POST /feedback  — delayed ground truth, appended to logs/feedback.jsonl

Implementation rules (§13):
- release resolved ONCE at startup from the pointer (fails loudly if missing);
- asyncio.Semaphore(1) around the LLM call; queue wait > LLM_MAX_QUEUE_WAIT_S
  -> 503 `busy` + Retry-After;
- request_id from a valid X-Request-ID header or generated (UUID4), echoed in
  the response header and body;
- per-request structured log (stdout + logs/requests.jsonl, allowlist, no raw
  text);
- the pipeline is synchronous, so it runs in a worker thread; the service is
  async.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.llm.base import (
    LLMClient,
    LLMConnectionError,
    LLMError,
    LLMHTTPError,
    LLMTimeoutError,
)
from app.core.llm.fake_client import FakeClient
from app.core.llm.ollama_client import OllamaClient
from app.core.pipelines.factory import build_pipeline
from app.core.schemas import Department, DocType
from app.service.config import Settings
from app.service.errors import ApiError, error_body
from app.service.release import ReleaseInfo, load_release
from app.service.reqlog import RequestLog

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
DOCUMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# Default FakeClient response (LLM_BACKEND=fake): schema-valid, all metadata
# absent -> needs_review=true (unknown/other), no grounding to satisfy.
_FAKE_RESPONSE = {
    "doc_type": "other",
    "department": "unknown",
    "document_number": "",
    "document_date": "",
    "deadline_date": "",
    "sender_name": "",
    "sender_inn": "",
    "recipient_name": "",
    "total_amount": "",
    "currency": "",
}


def _build_client(settings: Settings, release: ReleaseInfo) -> LLMClient:
    if settings.llm_backend == "fake":
        return FakeClient(response=_FAKE_RESPONSE)
    return OllamaClient(
        release.model_name,
        base_url=settings.ollama_base_url,
        connect_s=settings.llm_connect_timeout_s,
        request_s=settings.llm_request_timeout_s,
        think=release.cfg.get("think"),
    )


def _parse_json_object(body: bytes) -> dict:
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ApiError(422, "invalid_request", "body must be a JSON object") from e
    if not isinstance(data, dict):
        raise ApiError(422, "invalid_request", "body must be a JSON object")
    return data


def _parse_predict(body: bytes, settings: Settings) -> tuple[str, str | None]:
    """Validate the /predict body per the error contract. Model is not called."""
    data = _parse_json_object(body)
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ApiError(422, "empty_text", "text must be a non-empty string")
    non_space = sum(1 for ch in text if not ch.isspace())
    if non_space < settings.min_input_chars:
        raise ApiError(
            422, "text_too_short", f"need >= {settings.min_input_chars} non-space chars"
        )
    if len(text) > settings.max_input_chars:
        raise ApiError(
            422, "text_too_long", f"text exceeds {settings.max_input_chars} chars"
        )
    document_id = data.get("document_id")
    if document_id is not None and (
        not isinstance(document_id, str) or not DOCUMENT_ID_RE.match(document_id)
    ):
        raise ApiError(
            422,
            "invalid_request",
            "document_id must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$",
        )
    return text, document_id


def create_app(
    settings: Settings | None = None,
    *,
    client: LLMClient | None = None,
    release: ReleaseInfo | None = None,
) -> FastAPI:
    settings = settings or Settings()
    rel = release or load_release(settings.release_pointer)
    llm_client = client or _build_client(settings, rel)
    pipeline = build_pipeline(rel.cfg, llm_client, raise_on_llm_error=True)

    state = SimpleNamespace(
        settings=settings,
        release=rel,
        client=llm_client,
        pipeline=pipeline,
        semaphore=asyncio.Semaphore(1),
        reqlog=RequestLog(settings.log_dir),
    )

    app = FastAPI(title="intake-service", version=rel.release_id)
    app.state.intake = state

    # -- middleware: request_id + latency + structured log ----------------------
    @app.middleware("http")
    async def request_context(request: Request, call_next: Callable) -> Any:
        rid = request.headers.get("x-request-id", "")
        if not REQUEST_ID_RE.match(rid):
            rid = str(uuid.uuid4())
        request.state.request_id = rid
        request.state.log_record = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "request_id": rid,
            "route": request.url.path,
            "release_id": rel.release_id,
            "model_version": rel.model_version,
            "model_name": rel.model_name,
            "prompt_version": rel.prompt_version,
        }
        t0 = time.perf_counter()
        response = await call_next(request)
        record = request.state.log_record
        record["http_status"] = response.status_code
        record.setdefault("status", "ok" if response.status_code < 500 else "error")
        record["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        state.reqlog.emit(record)
        response.headers["X-Request-ID"] = rid
        return response

    # -- error contract ----------------------------------------------------------
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        record = getattr(request.state, "log_record", {})
        record["error_code"] = exc.code
        record["status"] = "error"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, request.state.request_id),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:  # noqa: ARG001
        record = getattr(request.state, "log_record", {})
        record["error_code"] = "internal_error"
        record["status"] = "error"
        return JSONResponse(
            status_code=500,
            content=error_body(
                "internal_error", "internal server error",
                getattr(request.state, "request_id", ""),
            ),
        )

    # -- routes -------------------------------------------------------------------
    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready() -> Any:
        if settings.llm_backend == "fake":
            return {"status": "ready", "llm_backend": "fake"}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0)) as http:
                resp = await http.get(f"{settings.ollama_base_url}/api/tags")
                resp.raise_for_status()
        except (httpx.HTTPError, ValueError):
            return JSONResponse(
                503, {"status": "unavailable", "reason": "llm_unreachable"}
            )
        models = {m.get("name"): m for m in resp.json().get("models", [])}
        if rel.model_name not in models:
            return JSONResponse(
                503, {"status": "unavailable", "reason": "model_unavailable"}
            )
        digest = models[rel.model_name].get("digest")
        if rel.model_digest and digest and digest != rel.model_digest:
            return {"status": "degraded", "reason": "model_digest_mismatch"}
        return {"status": "ready"}

    @app.get("/version")
    async def version() -> dict:
        return {
            "release_id": rel.release_id,
            "model_version": rel.model_version,
            "mlflow_run_id": rel.mlflow_run_id,
            "run_key": rel.run_key,
            "prompt_version": rel.prompt_version,
            "schema_version": rel.schema_version,
            "model_name": rel.model_name,
            "model_digest": rel.model_digest,
            "git_sha": rel.git_sha,
            "image_tag": settings.image_tag,
            "llm_backend": settings.llm_backend,
        }

    @app.post("/predict")
    async def predict(request: Request) -> Any:
        body = await request.body()
        if len(body) > settings.max_body_bytes:
            raise ApiError(413, "payload_too_large", "request body exceeds MAX_BODY_BYTES")
        text, document_id = _parse_predict(body, settings)

        # at most one LLM call at a time (VRAM exclusivity), bounded queue wait
        try:
            await asyncio.wait_for(
                state.semaphore.acquire(), timeout=settings.llm_max_queue_wait_s
            )
        except TimeoutError:
            raise ApiError(
                503, "busy", "queue wait exceeded", headers={"Retry-After": "1"}
            ) from None
        try:
            result = await asyncio.to_thread(pipeline.run, text)
        except LLMTimeoutError as e:
            raise ApiError(504, "llm_timeout", "Ollama request timed out") from e
        except LLMConnectionError as e:
            raise ApiError(502, "llm_unavailable", "Ollama unreachable") from e
        except LLMHTTPError as e:
            if e.status_code == 404:
                raise ApiError(
                    503, "model_unavailable", "model not present in Ollama"
                ) from e
            raise ApiError(502, "llm_unavailable", f"Ollama HTTP {e.status_code}") from e
        except LLMError as e:
            raise ApiError(502, "llm_unavailable", "LLM call failed") from e
        finally:
            state.semaphore.release()

        trace = pipeline.last_trace
        record = request.state.log_record
        record.update(
            {
                "status": "ok",
                "input_chars": len(text),
                "input_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "prompt_tokens": result.usage.prompt_tokens,
                "completion_tokens": result.usage.completion_tokens,
                "llm_calls": result.usage.llm_calls,
                "department": result.department.value,
                "doc_type": result.doc_type.value,
                "needs_review": result.needs_review,
                "review_reasons": [r.value for r in result.review_reasons],
                "repaired": trace.repaired,
                "truncated": trace.truncated,
                "document_id": document_id,
            }
        )
        if settings.log_input_text:
            record["input_text"] = text
        return {
            "request_id": request.state.request_id,
            "release": {
                "release_id": rel.release_id,
                "model_version": rel.model_version,
                "prompt_version": rel.prompt_version,
                "schema_version": rel.schema_version,
            },
            "doc_type": result.doc_type.value,
            "department": result.department.value,
            "metadata": result.metadata.model_dump(),
            "needs_review": result.needs_review,
            "review_reasons": [r.value for r in result.review_reasons],
        }

    @app.post("/feedback", status_code=202)
    async def feedback(request: Request) -> dict:
        body = await request.body()
        if len(body) > settings.max_body_bytes:
            raise ApiError(413, "payload_too_large", "request body exceeds MAX_BODY_BYTES")
        data = _parse_json_object(body)
        rid = data.get("request_id")
        if not isinstance(rid, str) or not rid.strip():
            raise ApiError(422, "invalid_request", "request_id (non-empty string) is required")
        dept = data.get("correct_department")
        doctype = data.get("correct_doc_type")
        if dept is not None and dept not in {d.value for d in Department}:
            raise ApiError(422, "invalid_request", "correct_department is not a valid department")
        if doctype is not None and doctype not in {d.value for d in DocType}:
            raise ApiError(422, "invalid_request", "correct_doc_type is not a valid doc_type")
        entry = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "request_id": rid.strip(),
            "correct_department": dept,
            "correct_doc_type": doctype,
        }
        path = settings.log_dir / "feedback.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return {"status": "accepted"}

    return app


# `app` is created lazily so that importing this module never builds the
# pipeline/client (tests import `create_app` and inject a FakeClient; uvicorn
# resolves `app.service.main:app` at startup, when the real env is in place).
_app: FastAPI | None = None


def get_app() -> FastAPI:
    global _app
    if _app is None:
        _app = create_app()
    return _app


def __getattr__(name: str) -> Any:
    if name == "app":
        return get_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
