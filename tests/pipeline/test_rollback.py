"""Tests for pipeline/rollback.py (PLAN.md §14.4, P7).

Dedicated rollback test file (Tier C). CPU-safe: a temporary SQLite MLflow store
(no server), a fake run dir, and FakeClient for any LLM path (conftest forces
LLM_BACKEND=fake). The shared `store` / `dirs` fixtures and the `_make_run`
helper live in `tests/pipeline/conftest.py` (defined once, shared with
`test_publish.py`); `publish` is used only to seed the two releases.

Covers: pointer flip + history event, MLflow alias flip, idempotent-twice, and
refusal of a target whose gate did not pass.
"""

from __future__ import annotations

import json

import pytest

from pipeline.publish import REGISTERED_MODEL, publish
from pipeline.rollback import RollbackRefused, rollback
from tests.pipeline.conftest import _make_run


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

        # a rollback event is appended to history.jsonl
        hist = [
            json.loads(line)
            for line in (rel / "history.jsonl").read_text(encoding="utf-8").splitlines()
            if line
        ]
        assert hist[-1]["event"] == "rollback"
        assert hist[-1]["release_id"] == "v1-baseline"
        assert hist[-1]["rolled_back_from"] == "v2-structured"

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
