"""Baseline pipeline — `v1-baseline` (PLAN.md §8.1).

Single zero-shot LLM call. Deliberately naive but *valid*:
1. Raw text (no normalization) → user message; short RU system prompt.
2. Schema `LLMOutputV1` passed in `format`.
3. Pydantic validate. On failure → needs_review=true, [schema_invalid], no retry.
4. Map to IntakeResult (no grounding/checksum/consistency; needs_review only on
   failure or unknown/other).
"""

from __future__ import annotations

from pathlib import Path

from app.core.llm.base import LLMClient, LLMError, LLMUsage
from app.core.pipelines.base import PipelineTrace
from app.core.schemas import (
    Department,
    DocType,
    ExtractedMetadata,
    IntakeResult,
    LLMOutputV1,
    ReviewReason,
    Usage,
    llm_json_schema,
)

_EMPTY_METADATA = ExtractedMetadata(
    document_number=None,
    document_date=None,
    deadline_date=None,
    sender_name=None,
    sender_inn=None,
    recipient_name=None,
    total_amount=None,
    currency=None,
)


def _usage(u: LLMUsage | None) -> Usage:
    u = u or LLMUsage(0, 0, 0)
    return Usage(
        prompt_tokens=u.prompt_tokens,
        completion_tokens=u.completion_tokens,
        llm_calls=1,
        latency_ms=u.latency_ms,
    )


class BaselinePipeline:
    def __init__(
        self,
        client: LLMClient,
        prompt_dir: str | Path = "prompts/v1",
        options: dict | None = None,
        raise_on_llm_error: bool = False,
    ) -> None:
        self._client = client
        self._options = options or {}
        # Service mode (PLAN.md §13): transport failures surface as 5xx instead
        # of a needs_review fallback. Eval mode (default) keeps the fallback.
        self._raise_on_llm_error = raise_on_llm_error
        d = Path(prompt_dir)
        self._system = (d / "system.ru.txt").read_text(encoding="utf-8")
        self._user_tpl = (d / "user.ru.txt").read_text(encoding="utf-8")
        self._schema = llm_json_schema(LLMOutputV1)
        self.last_trace = PipelineTrace()

    def run(self, text: str) -> IntakeResult:
        user = self._user_tpl.replace("{text}", text)
        usage: LLMUsage | None = None
        try:
            content, usage = self._client.complete(
                system=self._system, user=user, schema=self._schema, options=self._options
            )
        except LLMError:
            if self._raise_on_llm_error:
                raise
            res = self._fallback([ReviewReason.llm_error], usage)
        else:
            try:
                out = LLMOutputV1.model_validate_json(content)
            except Exception:
                res = self._fallback([ReviewReason.schema_invalid], usage)
            else:
                res = self._to_result(out, usage)
        valid = ReviewReason.schema_invalid not in res.review_reasons
        self.last_trace = PipelineTrace(
            first_pass_valid=valid,
            final_valid=valid,
            repaired=False,
            llm_calls=1,
        )
        return res

    def _to_result(self, out: LLMOutputV1, usage: LLMUsage | None) -> IntakeResult:
        reasons: list[ReviewReason] = []
        if out.department == Department.unknown:
            reasons.append(ReviewReason.unknown_department)
        if out.doc_type == DocType.other:
            reasons.append(ReviewReason.doc_type_other)
        return IntakeResult(
            doc_type=out.doc_type,
            department=out.department,
            metadata=ExtractedMetadata(
                document_number=out.document_number,
                document_date=out.document_date,
                deadline_date=out.deadline_date,
                sender_name=out.sender_name,
                sender_inn=out.sender_inn,
                recipient_name=out.recipient_name,
                total_amount=out.total_amount,
                currency=out.currency,
            ),
            needs_review=bool(reasons),
            review_reasons=reasons,
            rationale=None,
            usage=_usage(usage),
        )

    def _fallback(self, reasons: list[ReviewReason], usage: LLMUsage | None) -> IntakeResult:
        return IntakeResult(
            doc_type=DocType.other,
            department=Department.unknown,
            metadata=_EMPTY_METADATA,
            needs_review=True,
            review_reasons=reasons,
            rationale=None,
            usage=_usage(usage),
        )
