"""Structured pipeline — `v2-structured` (PLAN.md §8.2, components a-i).

Same model and decoding options as the baseline; the improvement comes from the
deterministic components, each switchable via the release config (for the
ablation ladder, §10.1):

  a normalize        b precheck         c injection_scan
  d budgeting        e rich_prompt      f schema_v2
  g repair           h post_validation  i review_aggregation

Key design (ADR-001): the decoder is given a FLAT schema (no anyOf/pattern),
so it can enforce it; values are then coerced to valid-or-null, which makes
`final_schema_valid_rate = 1.0` by construction.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.core.llm.base import LLMClient, LLMError, LLMUsage
from app.core.pipelines.base import PipelineTrace
from app.core.pipelines.normalize_values import to_internal
from app.core.schemas import (
    Department,
    DocType,
    ExtractedMetadata,
    IntakeResult,
    LLMOutputV1,
    LLMOutputV1Flat,
    LLMOutputV2,
    LLMOutputV2Flat,
    ReviewReason,
    Usage,
    llm_json_schema,
)
from app.core.text import amounts, dates_ru
from app.core.text.injection import has_injection
from app.core.text.inn import inn_ok
from app.core.text.normalize import normalize
from app.core.text.truncate import truncate_head, truncate_head_tail

# doc_type -> departments that are consistent with it (derived from
# configs/taxonomy.yaml routing; boundary types list both valid departments).
_ALLOWED_DEPT: dict[str, set[str]] = {
    "invoice": {"accounting"},
    "completion_act": {"accounting"},
    "delivery_note": {"accounting"},
    "contract": {"legal"},
    "claim": {"legal"},
    "hr_document": {"hr"},
    "commercial_offer": {"procurement", "sales"},
    "official_notice": {"legal", "accounting"},
    "it_request": {"it_support"},
    "general_letter": {"general_office"},
    "other": {"unknown"},
}

# (b) precheck: a document is "hopeless" if it has too few non-space chars or
# too low a Cyrillic+digit ratio (i.e. not a Russian business document).
_MIN_CYR_DIGIT_RATIO = 0.3


def _add_usage(a: LLMUsage, b: LLMUsage) -> LLMUsage:
    return LLMUsage(a.prompt_tokens + b.prompt_tokens,
                    a.completion_tokens + b.completion_tokens,
                    a.latency_ms + b.latency_ms)


def _empty_metadata() -> ExtractedMetadata:
    return ExtractedMetadata(
        document_number=None, document_date=None, deadline_date=None,
        sender_name=None, sender_inn=None, recipient_name=None,
        total_amount=None, currency=None,
    )


def _usage(u: LLMUsage | None, calls: int) -> Usage:
    u = u or LLMUsage(0, 0, 0)
    return Usage(prompt_tokens=u.prompt_tokens, completion_tokens=u.completion_tokens,
                 llm_calls=calls, latency_ms=u.latency_ms)


class StructuredPipeline:
    def __init__(
        self,
        client: LLMClient,
        prompt_dir: str | Path = "prompts/v2",
        options: dict | None = None,
        components: dict | None = None,
        input_cfg: dict | None = None,
        repair_cfg: dict | None = None,
        validation_cfg: dict | None = None,
        raise_on_llm_error: bool = False,
    ) -> None:
        self._client = client
        self._options = options or {}
        # Service mode (PLAN.md §13): transport failures surface as 5xx instead
        # of a needs_review fallback. Eval mode (default) keeps the fallback.
        self._raise_on_llm_error = raise_on_llm_error
        self._comp = {k: bool(v) for k, v in (components or {}).items()}
        inp = input_cfg or {}
        self._max_input_chars = int(inp.get("max_input_chars", 4500))
        self._head_ratio = float(inp.get("head_ratio", 0.6))
        self._min_input_chars = int(inp.get("min_input_chars", 15))
        # A2: truncation strategy. "head_tail" (default, v2) keeps head + tail;
        # "head" (v3-fast) keeps only the head — a pure truncation regression
        # that drops the tail where long/noisy docs keep their key facts.
        self._truncation = str(inp.get("truncation", "head_tail"))
        self._max_retries = int((repair_cfg or {}).get("max_retries", 0))
        val = validation_cfg or {}
        self._inn_checksum = bool(val.get("inn_checksum", True))
        self._type_department = bool(val.get("type_department", True))

        self._schema_v2 = self._comp.get("schema_v2", False)
        self._flat_model = LLMOutputV2Flat if self._schema_v2 else LLMOutputV1Flat
        self._internal_model = LLMOutputV2 if self._schema_v2 else LLMOutputV1

        d = Path(prompt_dir)
        self._system = (d / "system.ru.txt").read_text(encoding="utf-8")
        self._user_tpl = (d / "user.ru.txt").read_text(encoding="utf-8")
        # few-shot examples match the output shape (with/without rationale)
        few_name = "fewshot_v2.ru.txt" if self._schema_v2 else "fewshot_v1.ru.txt"
        few = d / few_name
        self._fewshot = few.read_text(encoding="utf-8") if few.exists() else ""
        self._schema = llm_json_schema(self._flat_model)
        # rationale is nice-to-have; a missing rationale must not fail the call
        self._required = [f for f in self._flat_model.model_fields if f != "rationale"]
        self.last_trace = PipelineTrace()

    # -- component switch -----------------------------------------------------
    def _c(self, name: str) -> bool:
        return self._comp.get(name, False)

    # -- (b) precheck ---------------------------------------------------------
    def _hopeless(self, text: str) -> bool:
        non_space = [ch for ch in text if not ch.isspace()]
        if len(non_space) < self._min_input_chars:
            return True
        cyr_digit = sum(
            1 for ch in non_space
            if ("а" <= ch <= "я" or ch == "ё" or ch.isdigit())
        )
        return (cyr_digit / len(non_space)) < _MIN_CYR_DIGIT_RATIO

    # -- (g) call with bounded repair ----------------------------------------
    def _call(self, system: str, user: str, trace: PipelineTrace):
        """Returns (flat_dict | None, usage, first_pass_valid, repaired)."""
        attempts = (self._max_retries + 1) if self._c("repair") else 1
        cur_user = user
        usage_total = LLMUsage(0, 0, 0)
        first_pass_valid = False
        for i in range(attempts):
            # LLMError (transport) propagates to run(); we do not retry it.
            content, usage = self._client.complete(
                system=system, user=cur_user, schema=self._schema,
                options=self._options,
            )
            usage_total = _add_usage(usage_total, usage)
            trace.llm_calls += 1
            self._check_overflow(usage, trace)
            try:
                obj = json.loads(content)
                if not isinstance(obj, dict):
                    raise ValueError("response is not a JSON object")
                missing = [k for k in self._required if k not in obj]
                if missing:
                    raise ValueError(f"missing keys: {missing}")
                if i == 0:
                    first_pass_valid = True
                return obj, usage_total, first_pass_valid, (i > 0)
            except Exception as e:  # noqa: BLE001 - repair path
                if i < attempts - 1:
                    cur_user = (
                        user
                        + "\n\nПредыдущий ответ был некорректным: "
                        + str(e)
                        + " Верни только валидный JSON по схеме."
                    )
        return None, usage_total, first_pass_valid, attempts > 1

    def _check_overflow(self, usage: LLMUsage, trace: PipelineTrace) -> None:
        num_ctx = int(self._options.get("num_ctx", 0))
        num_predict = int(self._options.get("num_predict", 0))
        if num_ctx and usage.prompt_tokens >= (num_ctx - num_predict):
            trace.context_overflow = True

    # -- (h) post-validation --------------------------------------------------
    def _ground(self, field: str, value: str, src: str) -> bool:
        if field in ("document_date", "deadline_date"):
            return dates_ru.is_date_grounded(value, src)
        if field == "total_amount":
            return amounts.is_amount_grounded(value, src)
        if field == "sender_inn":
            return value in src
        # names / document_number: normalized substring
        return value.casefold() in src.casefold()

    def _post_validate(self, internal: dict, src: str, reasons: list, trace: PipelineTrace) -> dict:
        fields = (
            "document_number", "document_date", "deadline_date", "sender_name",
            "sender_inn", "recipient_name", "total_amount", "currency",
        )
        total = sum(1 for f in fields if internal.get(f) is not None)
        grounded = 0
        for f in fields:
            v = internal.get(f)
            if v is None:
                continue
            if f == "currency":
                grounded += 1  # enum, not grounded against text
                continue
            if self._ground(f, v, src):
                grounded += 1
            else:
                internal[f] = None
                if ReviewReason.ungrounded_field not in reasons:
                    reasons.append(ReviewReason.ungrounded_field)
        trace.total_nonnull_values = total
        trace.grounded_values = grounded
        return internal

    # -- result builders ------------------------------------------------------
    def _to_result(self, internal: dict, reasons: list, usage: LLMUsage | None,
                   calls: int, trace: PipelineTrace) -> IntakeResult:
        # `internal` is already validated by run(); read fields directly.
        rationale = internal.get("rationale") if self._schema_v2 else None
        doc_type = DocType(internal["doc_type"])
        department = Department(internal["department"])
        # (i) review aggregation
        if department == Department.unknown:
            reasons.append(ReviewReason.unknown_department)
        if doc_type == DocType.other:
            reasons.append(ReviewReason.doc_type_other)
        reasons = list(dict.fromkeys(reasons))  # dedupe, keep order
        return IntakeResult(
            doc_type=doc_type,
            department=department,
            metadata=ExtractedMetadata(
                document_number=internal.get("document_number"),
                document_date=internal.get("document_date"),
                deadline_date=internal.get("deadline_date"),
                sender_name=internal.get("sender_name"),
                sender_inn=internal.get("sender_inn"),
                recipient_name=internal.get("recipient_name"),
                total_amount=internal.get("total_amount"),
                currency=internal.get("currency"),
            ),
            needs_review=bool(reasons),
            review_reasons=reasons,
            rationale=rationale,
            usage=_usage(usage, calls),
        )

    def _fallback(
        self, reasons: list, usage: LLMUsage | None, trace: PipelineTrace
    ) -> IntakeResult:
        reasons = list(dict.fromkeys(reasons))
        return IntakeResult(
            doc_type=DocType.other,
            department=Department.unknown,
            metadata=_empty_metadata(),
            needs_review=True,
            review_reasons=reasons,
            rationale=None,
            usage=_usage(usage, trace.llm_calls),
        )

    # -- entry point ----------------------------------------------------------
    def run(self, text: str) -> IntakeResult:
        trace = PipelineTrace()
        reasons: list[ReviewReason] = []

        # (a) normalization
        src = normalize(text) if self._c("normalize") else text

        # (b) precheck (no LLM call if hopeless)
        if self._c("precheck") and self._hopeless(src):
            trace.final_valid = True
            self.last_trace = trace
            return self._fallback([ReviewReason.low_text_quality], None, trace)

        # (c) injection scan (visibility only; does not alter routing)
        if self._c("injection_scan") and has_injection(src):
            reasons.append(ReviewReason.suspected_prompt_injection)

        # (d) context budgeting
        budgeted = src
        if self._c("budgeting"):
            if self._truncation == "head":
                budgeted, truncated = truncate_head(src, self._max_input_chars)
            else:
                budgeted, truncated = truncate_head_tail(
                    src, self._max_input_chars, self._head_ratio)
            if truncated:
                reasons.append(ReviewReason.truncated_input)
                trace.truncated = True

        # (e) rich prompt
        system = self._system
        if self._c("rich_prompt") and self._fewshot:
            system = system + "\n\n" + self._fewshot
        user = self._user_tpl.replace("{text}", budgeted)

        # (f) flat schema + (g) bounded repair
        try:
            flat, usage, first_pass, repaired = self._call(system, user, trace)
        except LLMError:
            if self._raise_on_llm_error:
                raise
            reasons.append(ReviewReason.llm_error)
            trace.final_valid = False
            self.last_trace = trace
            return self._fallback(reasons, None, trace)
        trace.first_pass_valid = first_pass
        trace.repaired = repaired
        if flat is None:
            reasons.append(ReviewReason.schema_invalid)
            trace.final_valid = False
            self.last_trace = trace
            return self._fallback(reasons, usage, trace)

        # coerce flat -> internal (valid-or-null)
        internal = to_internal(flat, with_rationale=self._schema_v2)

        # (h) post-validation: INN checksum, type-dept, grounding
        if self._c("post_validation"):
            if self._inn_checksum:
                # to_internal already nulls a bad INN; flag it from the raw value
                raw_inn = re.sub(r"\D", "", flat.get("sender_inn") or "")
                if len(raw_inn) in (10, 12) and not inn_ok(raw_inn):
                    internal["sender_inn"] = None
                    reasons.append(ReviewReason.invalid_inn_checksum)
            if self._type_department:
                allowed = _ALLOWED_DEPT.get(internal.get("doc_type", ""), set())
                if internal.get("department") not in allowed:
                    reasons.append(ReviewReason.type_department_mismatch)
            self._post_validate(internal, src, reasons, trace)

        # validate against the internal model (should always pass now)
        try:
            self._internal_model.model_validate(internal)
            trace.final_valid = True
        except Exception:  # noqa: BLE001
            trace.final_valid = False
            reasons.append(ReviewReason.schema_invalid)
            self.last_trace = trace
            return self._fallback(reasons, usage, trace)

        res = self._to_result(internal, reasons, usage, trace.llm_calls, trace)
        self.last_trace = trace
        return res
