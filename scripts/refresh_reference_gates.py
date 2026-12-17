#!/usr/bin/env python3
"""refresh_reference_gates.py — re-stamp committed reference gate reports.

The reference-gate test (tests/pipeline/test_reference_gate.py) asserts that each
committed ``artifacts/reference/<key>/gate_report.json`` is still fresh: its
``metrics_sha256`` and ``gate_sha256`` must match a re-run of
``pipeline.validate.evaluate_gate`` on the committed ``metrics.json`` with the
CURRENT ``configs/gate.yaml``. When the gate config changes (e.g. P12 adds the
optional ``routing_macro_f1_long`` check), the ``gate_sha256`` changes and the
committed reports go stale.

This script re-runs the gate on each reference's committed ``metrics.json``
(no inference, no Ollama) and rewrites the ``gate_report.json`` so the
``gate_sha256`` is fresh again. The ``metrics.json`` and ``lineage.json`` are
untouched — only the gate report is re-stamped.

Usage:  .venv/bin/python scripts/refresh_reference_gates.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from pipeline.validate import evaluate_gate, load_gate  # noqa: E402

REF = REPO / "artifacts" / "reference"
OUTCOMES = REF / "expected_gate_outcomes.json"


def main() -> int:
    gate = load_gate()
    data = json.loads(OUTCOMES.read_text(encoding="utf-8"))
    changed = 0
    for ref in data["references"]:
        d = REF / ref["key"]
        metrics = json.loads((d / "metrics.json").read_text(encoding="utf-8"))
        committed = json.loads((d / "gate_report.json").read_text(encoding="utf-8"))
        profile = committed["profile"]
        fresh = evaluate_gate(metrics, gate, profile)
        out = d / "gate_report.json"
        out.write_text(
            json.dumps(fresh.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        changed += 1
        print(
            f"{ref['key']}: profile={profile} status={fresh.status} "
            f"gate_sha256={fresh.gate_sha256[:12]}…"
        )
    print(f"refreshed {changed} reference gate report(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
