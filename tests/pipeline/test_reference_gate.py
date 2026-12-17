"""Reference-gate test (PLAN.md §15, P11).

Re-runs ``pipeline.validate.evaluate_gate`` on the committed real results in
``artifacts/reference/`` and asserts:

1. each reference's gate outcome matches ``expected_gate_outcomes.json``
   (recomputed with the CURRENT ``configs/gate.yaml``), and
2. the committed ``gate_report.json`` is still fresh — its recorded
   ``metrics_sha256`` / ``gate_sha256`` match a fresh re-run — so that a changed
   ``metrics.json`` or a changed gate config makes CI fail (stale references).

This is the CI stand-in for the live gate: it needs no Ollama, no GPU, no model.
``v3@eval_v2`` is added to ``expected_gate_outcomes.json`` in P12 (``eval_v2``
does not exist yet).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.validate import evaluate_gate, load_gate

REPO = Path(__file__).resolve().parents[2]
REF = REPO / "artifacts" / "reference"
OUTCOMES = REF / "expected_gate_outcomes.json"


def _refs() -> list[dict]:
    data = json.loads(OUTCOMES.read_text(encoding="utf-8"))
    refs = data["references"]
    assert refs, "expected_gate_outcomes.json has no references"
    return refs


REFS = _refs()


@pytest.fixture(scope="module")
def gate() -> dict:
    return load_gate()


def test_reference_layout_present() -> None:
    """Every referenced release+eval dir must carry metrics + gate report + lineage."""
    for ref in REFS:
        d = REF / ref["key"]
        assert d.is_dir(), f"missing reference dir: {d}"
        for name in ("metrics.json", "gate_report.json", "lineage.json"):
            assert (d / name).is_file(), f"missing {d / name}"


@pytest.mark.parametrize("ref", REFS, ids=[r["key"] for r in REFS])
def test_expected_gate_outcome(ref: dict, gate: dict) -> None:
    """Recompute the gate on the committed metrics; the status must match `expect`."""
    metrics = json.loads((REF / ref["key"] / "metrics.json").read_text(encoding="utf-8"))
    for profile, expected in ref["expect"].items():
        report = evaluate_gate(metrics, gate, profile)
        assert report.status == expected, (
            f"{ref['key']} under {profile!r}: got {report.status!r}, want {expected!r}"
        )


@pytest.mark.parametrize("ref", REFS, ids=[r["key"] for r in REFS])
def test_reference_is_fresh(ref: dict, gate: dict) -> None:
    """The committed gate_report.json must match a fresh re-run (no drift)."""
    d = REF / ref["key"]
    metrics = json.loads((d / "metrics.json").read_text(encoding="utf-8"))
    committed = json.loads((d / "gate_report.json").read_text(encoding="utf-8"))
    fresh = evaluate_gate(metrics, gate, committed["profile"])

    assert committed["metrics_sha256"] == fresh.metrics_sha256, (
        f"{ref['key']}: metrics.json changed since the reference was recorded"
    )
    assert committed["gate_sha256"] == fresh.gate_sha256, (
        f"{ref['key']}: configs/gate.yaml changed since the reference was recorded "
        "(re-run the reference generator to refresh artifacts/reference/)"
    )
    assert committed["status"] == fresh.status
