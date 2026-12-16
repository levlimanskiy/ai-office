"""Pydantic schemas — the single source of truth (PLAN.md §6).

Design rules (each removes a known constrained-decoding failure mode):
1. Flat objects, no nesting, no $ref (enums inlined by `llm_json_schema`).
2. Every field required, nullable where absent (`str | None` with no default).
3. Money and dates are strings with patterns (no float drift, grammar-friendly).
4. Enums for every closed set.
5. Field order is a design lever: V2 puts `rationale` first.
6. Pydantic validates everything after decoding, regardless of which JSON-Schema
   keywords the Ollama decoder enforces.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class Department(StrEnum):
    accounting = "accounting"
    legal = "legal"
    hr = "hr"
    procurement = "procurement"
    sales = "sales"
    it_support = "it_support"
    general_office = "general_office"
    unknown = "unknown"


class DocType(StrEnum):
    invoice = "invoice"
    contract = "contract"
    completion_act = "completion_act"
    delivery_note = "delivery_note"
    claim = "claim"
    hr_document = "hr_document"
    commercial_offer = "commercial_offer"
    official_notice = "official_notice"
    it_request = "it_request"
    general_letter = "general_letter"
    other = "other"


class Currency(StrEnum):
    RUB = "RUB"
    USD = "USD"
    EUR = "EUR"
    OTHER = "OTHER"


class ReviewReason(StrEnum):
    unknown_department = "unknown_department"
    doc_type_other = "doc_type_other"
    schema_invalid = "schema_invalid"
    ungrounded_field = "ungrounded_field"
    invalid_inn_checksum = "invalid_inn_checksum"
    type_department_mismatch = "type_department_mismatch"
    context_overflow = "context_overflow"
    truncated_input = "truncated_input"
    suspected_prompt_injection = "suspected_prompt_injection"
    low_text_quality = "low_text_quality"
    llm_error = "llm_error"


# --- field type aliases (PLAN.md §6) ----------------------------------------
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
DocNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Inn = Annotated[str, StringConstraints(pattern=r"^(\d{10}|\d{12})$")]
IsoDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Money = Annotated[str, StringConstraints(pattern=r"^\d{1,12}\.\d{2}$")]
Why = Annotated[str, StringConstraints(max_length=240)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- LLM output schemas (what the model must emit) --------------------------
class LLMOutputV1(_Strict):
    """Baseline: decision first, no rationale."""

    doc_type: DocType
    department: Department
    document_number: DocNo | None
    document_date: IsoDate | None
    deadline_date: IsoDate | None
    sender_name: Name | None
    sender_inn: Inn | None
    recipient_name: Name | None
    total_amount: Money | None
    currency: Currency | None


class LLMOutputV2(_Strict):
    """Candidate: same fields, `rationale` FIRST (logged, never scored)."""

    rationale: Why
    doc_type: DocType
    department: Department
    document_number: DocNo | None
    document_date: IsoDate | None
    deadline_date: IsoDate | None
    sender_name: Name | None
    sender_inn: Inn | None
    recipient_name: Name | None
    total_amount: Money | None
    currency: Currency | None


# --- Flat decoder schemas (PLAN.md §8.2 component f + ADR-001) --------------
# The Ollama/llama.cpp grammar converter does NOT enforce `pattern` wrapped in
# `anyOf` (our nullable fields). ADR-001: present the decoder a FLAT schema —
# every nullable field is a plain non-nullable string (sentinel "" for missing),
# enums kept where the value is always present. The decoder can enforce this
# (type: string + enum). Post-processing (normalize_values) maps sentinel -> None
# and coerces dates/amounts/INN to canonical form, so the internal V1/V2 model
# always validates -> final_schema_valid_rate = 1.0 by construction.
class LLMOutputV1Flat(_Strict):
    """Flat V1 for the decoder: all fields plain strings, no anyOf/pattern."""

    doc_type: DocType
    department: Department
    document_number: str
    document_date: str
    deadline_date: str
    sender_name: str
    sender_inn: str
    recipient_name: str
    total_amount: str
    currency: str


class LLMOutputV2Flat(_Strict):
    """Flat V2 for the decoder: `rationale` first, then the flat fields."""

    rationale: str
    doc_type: DocType
    department: Department
    document_number: str
    document_date: str
    deadline_date: str
    sender_name: str
    sender_inn: str
    recipient_name: str
    total_amount: str
    currency: str


# --- API-level models (what clients see; identical for every release) --------
class ExtractedMetadata(_Strict):
    """The 8 scored fields."""

    document_number: str | None
    document_date: str | None
    deadline_date: str | None
    sender_name: str | None
    sender_inn: str | None
    recipient_name: str | None
    total_amount: str | None
    currency: Currency | None


class Usage(_Strict):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 1
    latency_ms: int = 0


class ReleaseRef(_Strict):
    release_id: str
    model_version: int
    run_id: str | None = None
    prompt_version: str
    schema_version: str
    model_name: str


class IntakeResult(_Strict):
    """Pipeline output == eval unit."""

    doc_type: DocType
    department: Department
    metadata: ExtractedMetadata
    needs_review: bool
    review_reasons: list[ReviewReason]
    rationale: str | None = None
    usage: Usage = Usage()


class ErrorBody(_Strict):
    code: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorBody


# --- JSON-Schema helper for Ollama's `format` field -------------------------
def _inline_refs(node, defs: dict):
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            replacement = _inline_refs(defs[name], defs)
            for k, v in node.items():
                if k != "$ref":
                    replacement.setdefault(k, v)
            return replacement
        return {k: _inline_refs(v, defs) for k, v in node.items()}
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def _drop_titles(node) -> None:
    if isinstance(node, dict):
        node.pop("title", None)
        for v in node.values():
            _drop_titles(v)
    elif isinstance(node, list):
        for v in node:
            _drop_titles(v)


def llm_json_schema(model: type[BaseModel]) -> dict:
    """Return a flat JSON Schema for `model`: no $ref/$defs, no titles,
    additionalProperties:false preserved. Safe because our schemas are flat."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})
    schema = _inline_refs(schema, defs)
    _drop_titles(schema)
    return schema
