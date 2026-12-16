"""Tests for BaselinePipeline (PLAN.md §8.1) using FakeClient."""

from __future__ import annotations

from app.core.llm.base import LLMConnectionError
from app.core.llm.fake_client import FakeClient
from app.core.pipelines.baseline import BaselinePipeline
from app.core.schemas import Department, DocType, ReviewReason

PROMPTS = "prompts/v1"

VALID = {
    "doc_type": "invoice",
    "department": "accounting",
    "document_number": "СЧ-88",
    "document_date": "2026-11-15",
    "deadline_date": "2026-11-29",
    "sender_name": "Альфа Логистик",
    "sender_inn": "7743013901",
    "recipient_name": "Вектор Плюс",
    "total_amount": "45900.00",
    "currency": "RUB",
}


def _pipe(response=None, fail=None) -> BaselinePipeline:
    return BaselinePipeline(FakeClient(response=response, fail=fail), prompt_dir=PROMPTS)


class TestValid:
    def test_routes_and_extracts(self):
        p = _pipe(response=VALID)
        r = p.run("Счёт на оплату № СЧ-88 ...")
        assert r.department == Department.accounting
        assert r.doc_type == DocType.invoice
        assert r.metadata.total_amount == "45900.00"
        assert r.metadata.sender_inn == "7743013901"
        assert r.needs_review is False
        assert r.review_reasons == []

    def test_usage_propagated(self):
        p = _pipe(response=VALID)
        r = p.run("doc")
        assert r.usage.llm_calls == 1
        assert r.usage.prompt_tokens == 10
        assert r.usage.completion_tokens == 20

    def test_schema_passed_to_client(self):
        f = FakeClient(response=VALID)
        p = BaselinePipeline(f, prompt_dir=PROMPTS)
        p.run("doc")
        assert f.calls[0]["schema"] is not None
        assert f.calls[0]["schema"]["type"] == "object"
        # user message embeds the raw text
        assert "doc" in f.calls[0]["user"]


class TestReviewFlags:
    def test_unknown_department(self):
        v = dict(VALID, department="unknown")
        r = _pipe(response=v).run("doc")
        assert r.needs_review is True
        assert ReviewReason.unknown_department in r.review_reasons

    def test_doc_type_other(self):
        v = dict(VALID, doc_type="other")
        r = _pipe(response=v).run("doc")
        assert r.needs_review is True
        assert ReviewReason.doc_type_other in r.review_reasons

    def test_both_flags(self):
        v = dict(VALID, department="unknown", doc_type="other")
        r = _pipe(response=v).run("doc")
        assert set(r.review_reasons) == {
            ReviewReason.unknown_department,
            ReviewReason.doc_type_other,
        }


class TestFailures:
    def test_invalid_json(self):
        r = _pipe(response="this is not json").run("doc")
        assert r.needs_review is True
        assert r.review_reasons == [ReviewReason.schema_invalid]
        assert r.department == Department.unknown
        assert r.metadata.total_amount is None

    def test_extra_field_rejected(self):
        v = dict(VALID, bogus="x")
        r = _pipe(response=v).run("doc")
        assert r.review_reasons == [ReviewReason.schema_invalid]

    def test_llm_error(self):
        r = _pipe(fail=LLMConnectionError("down")).run("doc")
        assert r.needs_review is True
        assert r.review_reasons == [ReviewReason.llm_error]

    def test_never_raises(self):
        # contract: run() must not raise on bad model output
        _pipe(response=None).run("doc")
        _pipe(fail=LLMConnectionError("x")).run("doc")
