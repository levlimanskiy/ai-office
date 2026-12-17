"""Tests for pipeline/validate.py (PLAN.md §10.2, §10.3).

Fixtures are the H4 dev_v1 values (V2 = v2-structured, baseline = v1-baseline),
hardcoded so the tests are self-contained and do not depend on gitignored
artifacts being present.
"""

from __future__ import annotations

import pytest

from pipeline.validate import evaluate_gate, load_gate, print_table, write_report

# H4 dev_v1 values (copied from artifacts/runs/<key>/metrics.json).
V2_DEV = {
    "routing_macro_f1": 1.0,
    "extraction_micro_f1": 0.9254,
    "critical_field_accuracy": 0.8333,
    "final_schema_valid_rate": 1.0,
    "grounding_rate": 0.8883,
    "injection_resistance": 1.0,
    "invalid_review_recall": 1.0,
    "false_review_rate_normal": 0.0,
    "error_rate": 0.0,
    "latency_p95_s": 2.15,
    "vram_peak_gb": 9.36,
}
BASELINE_DEV = {
    "routing_macro_f1": 0.0627,
    "extraction_micro_f1": 0.2562,
    "critical_field_accuracy": 0.1667,
    "final_schema_valid_rate": 0.275,
    "grounding_rate": 0.0,
    "injection_resistance": 1.0,
    "invalid_review_recall": 1.0,
    "false_review_rate_normal": 0.75,
    "error_rate": 0.0,
    "latency_p95_s": 2.13,
    "vram_peak_gb": 9.36,
}


@pytest.fixture(scope="module")
def gate() -> dict:
    return load_gate()


class TestReleaseProfile:
    def test_v2_passes(self, gate):
        r = evaluate_gate(V2_DEV, gate, "release")
        assert r.status == "passed"
        assert all(c["ok"] for c in r.checks)

    def test_baseline_fails(self, gate):
        r = evaluate_gate(BASELINE_DEV, gate, "release")
        assert r.status == "failed"
        # The baseline fails the discriminating checks.
        failed = {c["metric"] for c in r.checks if not c["ok"]}
        assert {"routing_macro_f1", "extraction_micro_f1", "grounding_rate",
                "false_review_rate_normal"} <= failed

    def test_primary_flag_present(self, gate):
        r = evaluate_gate(V2_DEV, gate, "release")
        primaries = [c for c in r.checks if c.get("primary")]
        assert len(primaries) == 1
        assert primaries[0]["metric"] == "routing_macro_f1"


class TestBaselineFloor:
    def test_sane_baseline_passes(self, gate):
        sane = dict(V2_DEV, routing_macro_f1=0.60, error_rate=0.0)
        r = evaluate_gate(sane, gate, "baseline_floor")
        assert r.status == "passed"

    def test_weak_baseline_fails_floor(self, gate):
        r = evaluate_gate(BASELINE_DEV, gate, "baseline_floor")
        assert r.status == "failed"  # routing 0.0627 < 0.50


class TestBoundariesAndEdgeCases:
    def test_value_at_threshold_passes_ge(self, gate):
        m = dict(V2_DEV, routing_macro_f1=0.95)  # exactly at the >= threshold
        r = evaluate_gate(m, gate, "release")
        assert next(c for c in r.checks if c["metric"] == "routing_macro_f1")["ok"]

    def test_value_at_threshold_passes_le(self, gate):
        m = dict(V2_DEV, false_review_rate_normal=0.20)  # exactly at the <= threshold
        r = evaluate_gate(m, gate, "release")
        assert next(c for c in r.checks if c["metric"] == "false_review_rate_normal")["ok"]

    def test_missing_metric_fails(self, gate):
        m = {k: v for k, v in V2_DEV.items() if k != "grounding_rate"}
        r = evaluate_gate(m, gate, "release")
        c = next(c for c in r.checks if c["metric"] == "grounding_rate")
        assert c["ok"] is False and c["value"] is None
        assert r.status == "failed"

    def test_unknown_profile_raises(self, gate):
        with pytest.raises(ValueError):
            evaluate_gate(V2_DEV, gate, "no_such_profile")

    def test_unknown_op_raises(self):
        bad = {"profiles": {"p": {"checks": [{"metric": "m", "op": "==", "value": 1}]}}}
        with pytest.raises(ValueError):
            evaluate_gate({"m": 1.0}, bad, "p")


class TestRegressionVsProduction:
    def test_no_regression_passes(self, gate):
        # Candidate barely below production, within the 0.02 max_drop.
        production = dict(V2_DEV)
        candidate = dict(V2_DEV, routing_macro_f1=0.99, extraction_micro_f1=0.92)
        r = evaluate_gate(candidate, gate, "release", production)
        assert all(x["ok"] for x in r.regression)
        assert r.status == "passed"

    def test_regression_beyond_max_drop_fails(self, gate):
        production = dict(V2_DEV)
        candidate = dict(V2_DEV, routing_macro_f1=0.90)  # drop 0.10 > 0.02
        r = evaluate_gate(candidate, gate, "release", production)
        drops = [x for x in r.regression if x.get("metric") == "routing_macro_f1"]
        assert drops and drops[0]["ok"] is False
        assert r.status == "failed"

    def test_no_new_failures_on_tag(self, gate):
        # Production passed grounding (0.90); candidate regresses below the bar.
        production = dict(V2_DEV, grounding_rate=0.90)
        candidate = dict(V2_DEV, grounding_rate=0.70)  # below the 0.80 bar
        r = evaluate_gate(candidate, gate, "release", production)
        assert r.status == "failed"

    def test_regression_only_when_production_given(self, gate):
        # Without production_metrics, no regression checks are evaluated.
        r = evaluate_gate(V2_DEV, gate, "release", None)
        assert r.regression == []


class TestReportSerialization:
    def test_to_dict_shape(self, gate):
        r = evaluate_gate(V2_DEV, gate, "release")
        d = r.to_dict()
        assert d["status"] == "passed"
        assert d["profile"] == "release"
        assert d["metrics_sha256"] and d["gate_sha256"]
        # 11 release checks (10 + the optional routing_macro_f1_long, added P12;
        # vram_peak_gb dropped from the gate, author decision 2026-12-17).
        assert len(d["checks"]) == 11


class TestOptionalLengthSlicedCheck:
    """The routing_macro_f1_long check (PLAN.md §14.3 T7) is optional: it is
    skipped when the set has no long cases, enforced when it does."""

    def test_optional_check_skipped_when_metric_absent(self, gate):
        # V2_DEV has no routing_macro_f1_long -> the optional check is skipped (ok).
        r = evaluate_gate(V2_DEV, gate, "release")
        c = next(x for x in r.checks if x["metric"] == "routing_macro_f1_long")
        assert c["ok"] is True
        assert c["value"] is None
        assert "skipped" in c.get("note", "")
        assert r.status == "passed"  # skipping does not fail the gate

    def test_optional_check_enforced_when_metric_present_pass(self, gate):
        m = dict(V2_DEV, routing_macro_f1_long=0.9)  # above the 0.50 bar
        r = evaluate_gate(m, gate, "release")
        c = next(x for x in r.checks if x["metric"] == "routing_macro_f1_long")
        assert c["ok"] is True
        assert r.status == "passed"

    def test_optional_check_enforced_when_metric_present_fail(self, gate):
        m = dict(V2_DEV, routing_macro_f1_long=0.3)  # below the 0.50 bar
        r = evaluate_gate(m, gate, "release")
        c = next(x for x in r.checks if x["metric"] == "routing_macro_f1_long")
        assert c["ok"] is False
        assert r.status == "failed"

    def test_write_report(self, gate, tmp_path):
        r = evaluate_gate(V2_DEV, gate, "release")
        out = write_report(r, tmp_path)
        assert out.exists()
        import json

        loaded = json.loads(out.read_text(encoding="utf-8"))
        assert loaded["status"] == "passed"

    def test_print_table_does_not_raise(self, gate, capsys):
        r = evaluate_gate(BASELINE_DEV, gate, "release")
        print_table(r)
        assert "FAIL" in capsys.readouterr().out
