"""Tests for pipeline/lineage.py (PLAN.md §8.4)."""

from __future__ import annotations

import json

from pipeline.lineage import (
    code_sha256,
    is_complete,
    key_for,
    prompt_sha256,
    run_key,
    schema_sha256,
)


class TestRunKey:
    def test_deterministic_and_order_independent(self):
        a = {"x": 1, "y": "two"}
        b = {"y": "two", "x": 1}
        assert run_key(a) == run_key(b)
        assert len(run_key(a)) == 12

    def test_changes_with_content(self):
        assert run_key({"x": 1}) != run_key({"x": 2})


class TestHashes:
    def test_code_sha256_stable(self):
        assert code_sha256() == code_sha256()

    def test_prompt_sha256(self, tmp_path):
        d = tmp_path / "p"
        d.mkdir()
        (d / "a.txt").write_text("one")
        (d / "b.txt").write_text("two")
        h1 = prompt_sha256(d)
        (d / "b.txt").write_text("TWO")
        assert prompt_sha256(d) != h1

    def test_schema_sha256_canonical(self):
        s1 = {"a": 1, "b": [1, 2]}
        s2 = {"b": [1, 2], "a": 1}
        assert schema_sha256(s1) == schema_sha256(s2)
        assert schema_sha256(s1) != schema_sha256({"a": 2})


class TestKeyFor:
    def test_model_change_changes_key(self):
        lin = {
            "code_sha256": "c", "release_config_sha256": "r",
            "prompt_sha256": "p", "schema_sha256": "s",
            "eval_version": "dev_v1", "eval_sha256": "e",
            "seed": 42, "options": {"temperature": 0},
            "model_name": "qwen2.5:14b", "model_digest": None,
        }
        k1 = key_for(lin)
        lin2 = dict(lin, model_name="gemma4:12b")
        assert key_for(lin2) != k1

    def test_host_and_time_do_not_change_key(self):
        lin = {
            "code_sha256": "c", "release_config_sha256": "r",
            "prompt_sha256": "p", "schema_sha256": "s",
            "eval_version": "dev_v1", "eval_sha256": "e",
            "seed": 42, "options": {},
            "model_name": "m", "model_digest": None,
            "host": "h1", "started_at": "2026-01-01T00:00:00+00:00",
        }
        lin2 = dict(lin, host="h2", started_at="2027-01-01T00:00:00+00:00")
        assert key_for(lin) == key_for(lin2)


class TestIsComplete:
    def test_missing(self, tmp_path):
        assert not is_complete(tmp_path)

    def test_complete(self, tmp_path):
        for f in ("lineage.json", "metrics.json", "predictions.jsonl"):
            (tmp_path / f).write_text("{}")
        assert is_complete(tmp_path)

    def test_lineage_serializable(self, tmp_path):
        lin = {
            "code_sha256": "c", "release_config_sha256": "r",
            "prompt_sha256": "p", "schema_sha256": "s",
            "eval_version": "dev_v1", "eval_sha256": "e",
            "seed": 42, "options": {"temperature": 0},
            "model_name": "m", "model_digest": None,
        }
        (tmp_path / "lineage.json").write_text(json.dumps(lin))
        (tmp_path / "metrics.json").write_text("{}")
        (tmp_path / "predictions.jsonl").write_text("")
        assert is_complete(tmp_path)
