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


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
DocNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Inn = Annotated[str, StringConstraints(pattern=r"^(\d{10}|\d{12})$")]
IsoDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Money = Annotated[str, StringConstraints(pattern=r"^\d{1,12}\.\d{2}$")]
Why = Annotated[str, StringConstraints(max_length=240)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LLMOutputV1(_Strict):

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


# Декодер способен это выполнить (type: string + enum). Пост-обработка
class LLMOutputV1Flat(_Strict):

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


class ExtractedMetadata(_Strict):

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
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})
    schema = _inline_refs(schema, defs)
    _drop_titles(schema)
    return schema
