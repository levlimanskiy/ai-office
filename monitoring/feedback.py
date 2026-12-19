"""monitoring/feedback.py — точность маршрутизации по отложенным меткам

Сотрудники, перенаправляющие документ, вызывают POST /feedback {request_id,
correct_department}; запись дописывается в logs/feedback.jsonl. Этот модуль
присоединяет эти метки к logs/requests.jsonl по request_id и считает
скользящую точность маршрутизации. Сигнал активен, только когда меток >= min_labels
(30); до этого он отчитывается insufficient (непомеченные сигналы — слой
раннего предупреждения)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def routing_accuracy(
    requests_path: Path, feedback_path: Path, min_labels: int = 30
) -> dict[str, Any]:
    requests = {
        r["request_id"]: r for r in _load_jsonl(requests_path) if r.get("request_id")
    }
    feedback = _load_jsonl(feedback_path)
    labeled = [
        f for f in feedback
        if f.get("request_id") in requests and f.get("correct_department")
    ]
    labels = len(labeled)
    if labels < min_labels:
        return {
            "labels": labels, "min_labels": min_labels,
            "accuracy": None, "status": "insufficient",
        }
    correct = sum(
        1 for f in labeled
        if requests[f["request_id"]].get("department") == f["correct_department"]
    )
    accuracy = correct / labels
    return {"labels": labels, "min_labels": min_labels, "accuracy": accuracy, "correct": correct}


def evaluate(
    requests_path: Path, feedback_path: Path, thresholds: dict[str, Any]
) -> dict[str, Any]:
    t = thresholds["delayed_label_accuracy"]
    min_labels = t.get("min_labels", 30)
    result = routing_accuracy(requests_path, feedback_path, min_labels)
    if result["accuracy"] is None:
        result["status"] = "insufficient"
        return result
    acc = result["accuracy"]
    if acc < t["critical"]:
        result["status"] = "critical"
    elif acc < t["warn"]:
        result["status"] = "warn"
    else:
        result["status"] = "ok"
    return result


def main() -> int:
    import argparse
    import sys

    import yaml

    REPO = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(REPO))
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--requests", default=None, help="path to requests.jsonl")
    ap.add_argument("--feedback", default=None, help="path to feedback.jsonl")
    a = ap.parse_args()
    cfg = yaml.safe_load((REPO / "configs" / "monitoring.yaml").read_text(encoding="utf-8"))
    req = Path(a.requests) if a.requests else REPO / "logs" / "requests.jsonl"
    fb = Path(a.feedback) if a.feedback else REPO / "logs" / "feedback.jsonl"
    result = evaluate(req, fb, cfg["signals"])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
