from __future__ import annotations

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / "configs" / "gate.yaml"
LOCK = REPO / "configs" / "gate.lock"


def _lock() -> dict:
    assert LOCK.is_file(), "configs/gate.lock is missing (required by the gate-freeze rule)"
    return json.loads(LOCK.read_text(encoding="utf-8"))


def test_gate_lock_matches_gate_yaml() -> None:
    recorded = _lock()["gate_yaml_sha256"]
    actual = hashlib.sha256(GATE.read_bytes()).hexdigest()
    assert recorded == actual, (
        f"configs/gate.lock is stale: gate.yaml sha256 is {actual}, but the lock "
        f"records {recorded}. Update the lock AND file an ADR-002 amendment."
    )


def test_gate_lock_references_adr_and_date() -> None:
    lock = _lock()
    assert lock.get("adr") == "ADR-002", "gate.lock must reference ADR-002"
    assert lock.get("date"), "gate.lock must record a date"
