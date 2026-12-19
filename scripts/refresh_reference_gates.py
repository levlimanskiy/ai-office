#!/usr/bin/env python3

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
