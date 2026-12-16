"""Schema invariants (PLAN.md §6)."""

import app.core.schemas as s


def test_v1_v2_field_parity():
    v1 = set(s.LLMOutputV1.model_fields)
    v2 = set(s.LLMOutputV2.model_fields)
    assert v2 - {"rationale"} == v1


def test_llm_json_schema_has_no_ref_or_defs():
    for model in (s.LLMOutputV1, s.LLMOutputV2):
        blob = str(s.llm_json_schema(model))
        assert "$ref" not in blob
        assert "$defs" not in blob


def test_required_lists_all_properties():
    schema = s.llm_json_schema(s.LLMOutputV1)
    assert set(schema["properties"]) == set(schema["required"])


def test_additional_properties_false():
    assert s.llm_json_schema(s.LLMOutputV1)["additionalProperties"] is False


def test_inn_oracle():
    from app.core.text.inn import inn_ok

    assert inn_ok("7743013901") is True
    assert inn_ok("500112345631") is True
    assert inn_ok("7743013902") is False
