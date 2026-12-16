"""Tests for pipeline/publish.py + rollback.py + pyfunc (PLAN.md P7).

CPU-safe: a temporary SQLite MLflow store (no server), a fake run dir, and
FakeClient for any LLM path (conftest forces LLM_BACKEND=fake). The gate-report
signature is verified for real (metrics_sha256 / gate_sha256), so these tests
exercise the refusal logic, not just the happy path.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from pipeline import releases as R
from pipeline.publish import REGISTERED_MODEL, PublishRefused, publish
from pipeline.rollback import RollbackRefused, rollback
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


class TestPublishRefusals:
    def test_refuses_failed_gate(self, store, dirs):
        runs, _ = dirs
        _make_run(runs, "kfail", "v2-structured", "failed")
        with pytest.raises(PublishRefused, match="non-passed gate"):
            publish("kfail", allow_dirty=True)

    def test_refuses_tampered_metrics(self, store, dirs):
        runs, _ = dirs
        rd = _make_run(runs, "ktamper", "v2-structured", "passed")
        # Tamper with the metrics after the gate was signed -> signature breaks.
        bad = dict(METRICS, routing_macro_f1=0.1)
        (rd / "metrics.json").write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(PublishRefused, match="signature invalid"):
            publish("ktamper", allow_dirty=True)

    def test_refuses_missing_gate_report(self, store, dirs):
        runs, _ = dirs
        _make_run(runs, "knone", "v2-structured", None)  # no gate_report.json
        with pytest.raises(PublishRefused, match="no gate_report.json"):
            publish("knone", allow_dirty=True)

    def test_refuses_missing_run_dir(self, store, dirs):
        with pytest.raises(PublishRefused, match="run dir not found"):
            publish("does-not-exist", allow_dirty=True)


class TestPublishHappyPath:
    def test_publish_then_idempotent(self, store, dirs):
        runs, rel = dirs
        _make_run(runs, "kpass", "v2-structured", "passed")

        assert publish("kpass", allow_dirty=True) == "published"
        cur = json.loads((rel / "current.json").read_text(encoding="utf-8"))
        assert cur["release_id"] == "v2-structured"
        assert cur["run_key"] == "kpass"
        assert cur["gate_status"] == "passed"
        assert cur["bootstrap"] is False

        # second invocation: no-op
        assert publish("kpass", allow_dirty=True) == "already_published"

        # history has exactly one publish event
        hist_lines = (rel / "history.jsonl").read_text(encoding="utf-8").splitlines()
        hist = [json.loads(line) for line in hist_lines if line]
        assert [e["event"] for e in hist] == ["publish"]

    def test_bootstrap_seed_then_guard(self, store, dirs):
        runs, rel = dirs
        # v1 is the bootstrap seed (no gate requirement).
        _make_run(runs, "kboot", "v1-baseline", None)
        assert publish("kboot", bootstrap=True, allow_dirty=True) == "published"
        cur = json.loads((rel / "current.json").read_text(encoding="utf-8"))
        assert cur["release_id"] == "v1-baseline"
        assert cur["bootstrap"] is True

        # a second bootstrap is refused once a production release exists
        _make_run(runs, "kboot2", "v2-structured", None)
        with pytest.raises(PublishRefused, match="bootstrap is only valid"):
            publish("kboot2", bootstrap=True, allow_dirty=True)

    def test_promote_after_bootstrap(self, store, dirs):
        runs, rel = dirs
        _make_run(runs, "kboot", "v1-baseline", None)
        publish("kboot", bootstrap=True, allow_dirty=True)
        _make_run(runs, "kpass", "v2-structured", "passed")
        assert publish("kpass", allow_dirty=True) == "published"

        cur = json.loads((rel / "current.json").read_text(encoding="utf-8"))
        assert cur["release_id"] == "v2-structured"
        # the bootstrap seed is now the rollback target
        assert cur["previous"]["release_id"] == "v1-baseline"


class TestRollback:
    def _publish_two(self, store, dirs):
        runs, rel = dirs
        _make_run(runs, "kboot", "v1-baseline", None)
        publish("kboot", bootstrap=True, allow_dirty=True)
        _make_run(runs, "kpass", "v2-structured", "passed")
        publish("kpass", allow_dirty=True)
        return runs, rel

    def test_rollback_to_previous(self, store, dirs):
        runs, rel = self._publish_two(store, dirs)
        before = json.loads((rel / "current.json").read_text(encoding="utf-8"))
        assert before["release_id"] == "v2-structured"

        assert rollback(reason="regression", operator="test") == "rolled_back"
        cur = json.loads((rel / "current.json").read_text(encoding="utf-8"))
        assert cur["release_id"] == "v1-baseline"
        assert cur["rolled_back_from"] == "v2-structured"
        # the bad release is now the rollback target (so we can roll forward)
        assert cur["previous"]["release_id"] == "v2-structured"

        # MLflow aliases flipped: production -> v1, previous -> v2 (forensics)
        import mlflow

        client = mlflow.MlflowClient()
        prod = client.get_model_version_by_alias(REGISTERED_MODEL, "production")
        prev = client.get_model_version_by_alias(REGISTERED_MODEL, "previous")
        assert prod.version == cur["model_version"]
        assert prev.version == before["model_version"]
        bad = client.get_model_version(REGISTERED_MODEL, before["model_version"])
        assert bad.tags.get("status") == "rolled_back"

    def test_rollback_idempotent(self, store, dirs):
        self._publish_two(store, dirs)
        rollback(to="v1-baseline", reason="first", operator="test")
        # second rollback to the SAME target: already there -> no-op
        assert rollback(to="v1-baseline", reason="second", operator="test") == "already_current"

    def test_rollback_refuses_no_production(self, store, dirs):
        with pytest.raises(RollbackRefused, match="no production release"):
            rollback()

    def test_rollback_refuses_unknown_target(self, store, dirs):
        runs, rel = dirs
        _make_run(runs, "kboot", "v1-baseline", None)
        publish("kboot", bootstrap=True, allow_dirty=True)
        # a release that was never published has no history event -> refused
        with pytest.raises(RollbackRefused, match="no publish/bootstrap event"):
            rollback(to="v2-structured")

    def test_verify_target_refuses_failed_gate(self, store, dirs):
        from pipeline.rollback import _verify_target

        runs, _ = dirs
        _make_run(runs, "kbad", "v2-structured", "failed")
        with pytest.raises(RollbackRefused, match="not passed"):
            _verify_target({"run_key": "kbad", "event": "publish"})
        # a bootstrap seed is a valid target even without a passed gate
        _make_run(runs, "kboot", "v1-baseline", None)
        _verify_target({"run_key": "kboot", "event": "bootstrap"})  # no raise


class TestPyfunc:
    def test_roundtrip_load_predict(self, store, dirs):
        import mlflow.pyfunc as pyfunc

        runs, _ = dirs
        _make_run(runs, "kpy", "v2-structured", "passed")
        publish("kpy", allow_dirty=True)

        cur = json.loads((R.CURRENT).read_text(encoding="utf-8"))
        version = cur["model_version"]
        loaded = pyfunc.load_model(f"models:/{REGISTERED_MODEL}/{version}")
        out = loaded.predict({"text": "Счёт на оплату № СЧ-1 от 01.01.2026. Итого: 100,00 руб."})
        # FakeClient returns a canned result; we only assert the shape is intact.
        assert set(out) >= {"doc_type", "department", "metadata", "needs_review", "review_reasons"}

    def test_direct_run(self):
        from app.core.pyfunc import IntakePyfunc

        cfg = yaml.safe_load(
            (REPO / "configs" / "releases" / "v2-structured.yaml").read_text(encoding="utf-8")
        )
        out = IntakePyfunc(cfg).run("Счёт на оплату № СЧ-1 от 01.01.2026. Итого: 100,00 руб.")
        assert "doc_type" in out and "department" in out


class TestPrepareContract:
    def test_main_stdout_is_only_the_key(self, monkeypatch, capsys):
        import sys

        from pipeline import prepare as P

        # build_lineage_for is CPU-safe under LLM_BACKEND=fake (no Ollama call)
        monkeypatch.setattr(
            sys, "argv", ["prepare.py", "--release", "v2-structured", "--eval", "eval_v1"]
        )
        assert P.main() == 0
        out = capsys.readouterr().out
        lines = [line for line in out.splitlines() if line.strip()]
        # the DAG XCom contract: the only stdout line is the 12-hex-char run key
        assert len(lines) == 1
        assert len(lines[0]) == 12
        assert all(c in "0123456789abcdef" for c in lines[0])

    def test_prepare_logs_to_stderr_not_stdout(self, capsys):
        from pipeline.prepare import prepare

        key = prepare("v2-structured", "eval_v1")
        out = capsys.readouterr()
        assert out.out == ""  # prepare() itself writes nothing to stdout
        assert key in out.err  # ... it logs the key to stderr
        assert len(key) == 12
