"""Tests for pipeline/publish.py + pyfunc (PLAN.md P7).

Rollback coverage lives in the dedicated `test_rollback.py` (it reuses the
`store` / `dirs` fixtures and `_make_run` helper in `conftest.py`).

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
from tests.pipeline.conftest import METRICS, _make_run

REPO = Path(__file__).resolve().parent.parent.parent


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
