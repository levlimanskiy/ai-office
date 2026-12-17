"""Tests for monitoring/report.py (PLAN.md §14.1, §14.2). CPU-only, synthetic logs."""

from __future__ import annotations

import json

import monitoring.report as R


def _rec(**kw) -> dict:
    base = {
        "request_id": kw.get("request_id", "r"),
        "http_status": 200,
        "status": "ok",
        "latency_ms": 1500,
        "release_id": "v2-structured",
        "input_chars": 500,
        "prompt_tokens": 2000,
        "completion_tokens": 100,
        "department": "accounting",
        "needs_review": False,
        "review_reasons": [],
        "repaired": False,
        "truncated": False,
    }
    base.update(kw)
    return base


def _thresholds() -> dict:
    return {
        "error_rate": {"warn": 0.02, "critical": 0.05},
        "latency_p95_ratio": {"warn": 1.5, "critical": 3.0},
        "review_rate_delta_pp": {"warn": 10.0, "critical": 20.0},
        "truncated_or_ungrounded_rate": {"warn": 0.05, "critical": 0.15},
        "context_overflow_rate": {"warn": 0.0, "critical": 0.02},
        "repair_rate": {"warn": 0.10, "critical": 0.25},
        "input_length_psi": {"warn": 0.10, "critical": 0.25},
        "department_mix_psi": {"warn": 0.10, "critical": 0.25},
    }


def _reference() -> dict:
    return {
        "latency_p95_s": 2.0,
        "review_rate": 0.1,
        "input_length_ref": [400, 500, 600, 700, 800],
        "department_ref": {
            "accounting": 6, "legal": 3, "hr": 1, "it_support": 1,
            "procurement": 1, "sales": 2, "general_office": 3, "unknown": 3,
        },
    }


def _healthy_records() -> list[dict]:
    """Observed distribution matches the reference -> PSI ~ 0, all signals ok."""
    ref = _reference()
    depts: list[str] = []
    for d, c in ref["department_ref"].items():
        depts += [d] * c
    lens = ref["input_length_ref"]
    return [
        _rec(input_chars=lens[i % len(lens)], department=depts[i % len(depts)])
        for i in range(50)
    ]


def test_healthy_log_all_ok() -> None:
    signals = R.compute_signals(_healthy_records(), _reference(), _thresholds())
    names = {s["signal"]: s["status"] for s in signals}
    for sig in ("error_rate", "latency_p95_ratio", "review_rate_delta_pp",
                "repair_rate", "input_length_psi", "department_mix_psi"):
        assert names[sig] == "ok", f"{sig}: {names}"
    assert R.overall_status(signals) == "ok"


def test_incident_log_critical() -> None:
    records = []
    for i in range(50):
        if i < 6:
            records.append(_rec(http_status=500, error_code="llm_error"))
        else:
            records.append(_rec(
                latency_ms=8000,
                needs_review=True,
                review_reasons=["truncated_input", "ungrounded_field"],
                repaired=True,
                input_chars=4000,
            ))
    signals = R.compute_signals(records, _reference(), _thresholds())
    names = {s["signal"]: s["status"] for s in signals}
    assert names["error_rate"] == "critical"            # 6/50 = 12% > 5%
    assert names["latency_p95_ratio"] == "critical"     # 8s / 2s = 4x > 3x
    assert names["review_rate_delta_pp"] == "critical"  # 88% vs 10% = +78pp
    assert names["truncated_or_ungrounded_rate"] == "critical"
    assert names["repair_rate"] == "critical"
    assert R.overall_status(signals) == "critical"


def test_psi_numeric_identical_is_zero() -> None:
    assert R.psi_numeric([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 0.0


def test_psi_numeric_shifted_is_positive() -> None:
    assert R.psi_numeric([100, 200, 300], [1, 2, 3]) > 0.0


def test_psi_categorical_identical_is_zero() -> None:
    ref = {"a": 5, "b": 5}
    assert R.psi_categorical(["a"] * 5 + ["b"] * 5, ref) == 0.0


def test_psi_categorical_shifted_is_positive() -> None:
    ref = {"a": 5, "b": 5}
    assert R.psi_categorical(["a"] * 10, ref) > 0.0


def test_summarize_fields() -> None:
    records = [
        _rec(department="accounting"),
        _rec(department="legal", http_status=500, error_code="llm_error"),
    ]
    s = R.summarize(records)
    assert s["requests"] == 2
    assert s["error_rate"] == 0.5
    assert s["error_by_code"] == {"llm_error": 1}
    assert s["department_mix"] == {"accounting": 1, "legal": 1}
    assert "v2-structured" in s["latency_per_release"]
    assert s["input_length"]["mean"] is not None


def test_empty_records() -> None:
    assert R.compute_signals([], _reference(), _thresholds()) == []
    assert R.summarize([]) == {"requests": 0}
    assert R.overall_status([]) == "ok"


def test_load_requests_window(tmp_path) -> None:
    p = tmp_path / "requests.jsonl"
    recs = [_rec(request_id=f"r{i}") for i in range(10)]
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    assert len(R.load_requests(p, None)) == 10
    assert len(R.load_requests(p, 3)) == 3
    assert R.load_requests(p, 3)[-1]["request_id"] == "r9"
    assert R.load_requests(tmp_path / "missing.jsonl", 5) == []


def test_select_records_windows_predict_not_all() -> None:
    """Regression: the window applies to /predict records, not to all records.

    A burst of /health checks after a replay must not push the /predict records
    out of the window (which would score 0 records).
    """
    predicts = [_rec(request_id=f"p{i}", route="/predict") for i in range(5)]
    healths = [_rec(request_id=f"h{i}", route="/health") for i in range(40)]
    records = predicts + healths  # 5 /predict, then 40 /health (last 40 are health)
    # window=5 must return the 5 /predict records, not 0 (the old bug).
    sel = R.select_records(records, 5)
    assert len(sel) == 5
    assert all(r["route"] == "/predict" for r in sel)
    # window larger than the /predict count returns all /predict records.
    assert len(R.select_records(records, 100)) == 5
    # no route field (synthetic) -> passes through, windowed as before.
    plain = [_rec(request_id=f"r{i}") for i in range(10)]
    assert len(R.select_records(plain, 3)) == 3
