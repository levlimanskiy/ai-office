"""Tests for pipeline/evaluate.py (CPU-safe: FakeClient + --no-mlflow)."""

from __future__ import annotations

import json

import pytest

from pipeline import evaluate as E

VALID = {
    "doc_type": "invoice",
    "department": "accounting",
    "document_number": "СЧ-88",
    "document_date": "2026-11-15",
    "deadline_date": "2026-11-29",
    "sender_name": "Альфа Логистик",
    "sender_inn": "7743013901",
    "recipient_name": "Вектор Плюс",
    "total_amount": "45900.00",
    "currency": "RUB",
}


@pytest.fixture
def cfg():
    return E.load_release_config(E.REPO / "configs" / "releases" / "v1-baseline.yaml")


@pytest.fixture
def fake_build(monkeypatch):
    monkeypatch.setattr(
        E, "build_client", lambda c, m: E.FakeClient(response=VALID)
    )


def _run_dirs(tmp_path):
    return [d for d in tmp_path.iterdir() if d.is_dir() and not d.name.startswith(".tmp")]


class TestEvaluate:
    def test_end_to_end(self, tmp_path, monkeypatch, cfg, fake_build):
        monkeypatch.setattr(E, "RUNS", tmp_path)
        m = E.evaluate(cfg, "fake-model", "dev_v1", 1, no_mlflow=True)
        dirs = _run_dirs(tmp_path)
        assert len(dirs) == 1
        run_dir = dirs[0]
        assert E.lineage.is_complete(run_dir)

        lin = json.loads((run_dir / "lineage.json").read_text())
        assert lin["model_name"] == "fake-model"
        assert lin["eval_version"] == "dev_v1"
        assert lin["code_sha256"] == E.lineage.code_sha256()
        assert lin["git_sha"] is None  # no git repo

        # every case predicted the canned valid answer
        raw = (run_dir / "predictions.jsonl").read_text().splitlines()
        preds = [json.loads(line) for line in raw if line]
        assert len(preds) == 40  # dev_v1
        assert all(p["pred"]["department"] == "accounting" for p in preds)
        assert m["final_schema_valid_rate"] == 1.0
        assert 0.0 <= m["routing_accuracy"] <= 1.0

        # csvs
        assert (run_dir / "confusion_matrix.csv").is_file()
        assert (run_dir / "per_case.csv").is_file()

    def test_idempotent_skip(self, tmp_path, monkeypatch, cfg, fake_build, capsys):
        monkeypatch.setattr(E, "RUNS", tmp_path)
        E.evaluate(cfg, "fake-model", "dev_v1", 1, no_mlflow=True)
        first = _run_dirs(tmp_path)[0]
        pred_before = (first / "predictions.jsonl").read_text()

        E.evaluate(cfg, "fake-model", "dev_v1", 1, no_mlflow=True)
        out = capsys.readouterr().out
        assert "already complete" in out
        assert (first / "predictions.jsonl").read_text() == pred_before
        assert len(_run_dirs(tmp_path)) == 1

    def test_force_rerun(self, tmp_path, monkeypatch, cfg, fake_build):
        monkeypatch.setattr(E, "RUNS", tmp_path)
        E.evaluate(cfg, "fake-model", "dev_v1", 1, no_mlflow=True)
        first = _run_dirs(tmp_path)[0]
        E.evaluate(cfg, "fake-model", "dev_v1", 1, force=True, no_mlflow=True)
        assert E.lineage.is_complete(first)
        assert len(_run_dirs(tmp_path)) == 1

    def test_repeat_agreement(self, tmp_path, monkeypatch, cfg, fake_build):
        monkeypatch.setattr(E, "RUNS", tmp_path)
        m = E.evaluate(cfg, "fake-model", "dev_v1", 2, no_mlflow=True)
        # deterministic fake -> identical repeats
        assert m["repeat_agreement"] == 1.0
        assert m["compared"] == 40
        # predictions contain both repeats
        preds = _run_dirs(tmp_path)[0] / "predictions.jsonl"
        lines = [line for line in preds.read_text().splitlines() if line]
        assert len(lines) == 80

    def test_model_change_changes_key(self, tmp_path, monkeypatch, cfg, fake_build):
        monkeypatch.setattr(E, "RUNS", tmp_path)
        E.evaluate(cfg, "model-a", "dev_v1", 1, no_mlflow=True)
        E.evaluate(cfg, "model-b", "dev_v1", 1, no_mlflow=True)
        assert len(_run_dirs(tmp_path)) == 2

    def test_schema_invalid_counts(self, tmp_path, monkeypatch, cfg):
        # default FakeClient returns "{}" -> schema_invalid on every case
        monkeypatch.setattr(E, "build_client", lambda c, m: E.FakeClient())
        monkeypatch.setattr(E, "RUNS", tmp_path)
        m = E.evaluate(cfg, "fake-model", "dev_v1", 1, no_mlflow=True)
        assert m["final_schema_valid_rate"] == 0.0
        assert m["first_pass_schema_valid_rate"] == 0.0
