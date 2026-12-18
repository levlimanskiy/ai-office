"""Shared fixtures for the pipeline publish/rollback tests (PLAN.md P7).

CPU-safe: a temporary SQLite MLflow store (no server) and a temp release tree
(not the real `releases/`). `store` and `dirs` are pytest fixtures (auto-
discovered here, so test modules use them without importing); `_make_run` and
the `METRICS` / `GATE` constants are plain objects imported by the test modules
that build fake run dirs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from pipeline import releases as R
from pipeline.validate import _canonical_sha256

REPO = Path(__file__).resolve().parent.parent.parent
GATE = yaml.safe_load((REPO / "configs" / "gate.yaml").read_text(encoding="utf-8"))

METRICS = {
    "routing_macro_f1": 1.0,
    "extraction_micro_f1": 0.94,
    "final_schema_valid_rate": 1.0,
    "error_rate": 0.0,
}


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Isolated SQLite MLflow store + artifact dir (no server, no repo pollution)."""
    db = tmp_path / "mlflow.db"
    artifacts = tmp_path / "mlartifacts"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{db}")
    monkeypatch.setenv("MLFLOW_ARTIFACTS_URI", f"file://{artifacts}")
    return db


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    """Point the release-record helpers at a temp tree (not the real releases/)."""
    runs = tmp_path / "runs"
    rel = tmp_path / "releases"
    runs.mkdir()
    rel.mkdir()
    monkeypatch.setattr(R, "RUNS", runs)
    monkeypatch.setattr(R, "CURRENT", rel / "current.json")
    monkeypatch.setattr(R, "HISTORY", rel / "history.jsonl")
    return runs, rel


def _make_run(runs: Path, key: str, release_id: str, gate_status: str | None) -> Path:
    rd = runs / key
    rd.mkdir(parents=True)
    metrics = dict(METRICS)
    (rd / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    if gate_status is not None:
        report = {
            "status": gate_status,
            "profile": "release",
            "checks": [],
            "regression": [],
            "metrics_sha256": _canonical_sha256(metrics),
            "gate_sha256": _canonical_sha256(GATE),
        }
        (rd / "gate_report.json").write_text(json.dumps(report), encoding="utf-8")
    lineage = {
        "release_id": release_id,
        "eval_version": "eval_v1",
        "model_name": "qwen2.5:14b",
        "model_digest": "digest-abc",
        "git_sha": None,
        "code_sha256": "code-def",
    }
    (rd / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")
    return rd
