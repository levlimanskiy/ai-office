"""Tests for monitoring/feedback.py (PLAN.md §14.2 delayed-label accuracy)."""

from __future__ import annotations

import json
from pathlib import Path

import monitoring.feedback as F


def _write(path: Path, records: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def _thresholds() -> dict:
    return {"delayed_label_accuracy": {"min_labels": 30, "warn": 0.80, "critical": 0.70}}


def test_insufficient_labels(tmp_path: Path) -> None:
    req = tmp_path / "requests.jsonl"
    fb = tmp_path / "feedback.jsonl"
    _write(req, [{"request_id": f"r{i}", "department": "accounting"} for i in range(40)])
    _write(fb, [{"request_id": f"r{i}", "correct_department": "accounting"} for i in range(10)])
    result = F.evaluate(req, fb, _thresholds())
    assert result["status"] == "insufficient"
    assert result["accuracy"] is None
    assert result["labels"] == 10


def test_high_accuracy_ok(tmp_path: Path) -> None:
    req = tmp_path / "requests.jsonl"
    fb = tmp_path / "feedback.jsonl"
    _write(req, [{"request_id": f"r{i}", "department": "accounting"} for i in range(40)])
    _write(fb, [{"request_id": f"r{i}", "correct_department": ("accounting" if i < 35 else "legal")}
                for i in range(40)])
    result = F.evaluate(req, fb, _thresholds())
    assert result["labels"] == 40
    assert result["accuracy"] == 0.875
    assert result["status"] == "ok"


def test_warn_band(tmp_path: Path) -> None:
    req = tmp_path / "requests.jsonl"
    fb = tmp_path / "feedback.jsonl"
    _write(req, [{"request_id": f"r{i}", "department": "accounting"} for i in range(40)])
    _write(fb, [{"request_id": f"r{i}", "correct_department": ("accounting" if i < 30 else "legal")}
                for i in range(40)])
    result = F.evaluate(req, fb, _thresholds())
    assert result["accuracy"] == 0.75
    assert result["status"] == "warn"


def test_low_accuracy_critical(tmp_path: Path) -> None:
    req = tmp_path / "requests.jsonl"
    fb = tmp_path / "feedback.jsonl"
    _write(req, [{"request_id": f"r{i}", "department": "accounting"} for i in range(40)])
    _write(fb, [{"request_id": f"r{i}", "correct_department": ("accounting" if i < 20 else "legal")}
                for i in range(40)])
    result = F.evaluate(req, fb, _thresholds())
    assert result["accuracy"] == 0.5
    assert result["status"] == "critical"


def test_missing_files(tmp_path: Path) -> None:
    result = F.evaluate(tmp_path / "no.jsonl", tmp_path / "no.jsonl", _thresholds())
    assert result["status"] == "insufficient"
    assert result["labels"] == 0
