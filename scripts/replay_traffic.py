#!/usr/bin/env python3
"""replay_traffic.py — P12 traffic replay against a running intake service (PLAN.md §14.3).

Replays a dataset (default `eval/drift_v1.jsonl`) against the live `/predict`
endpoint so the service writes real request-log records that
`monitoring/report.py` can then score against the §14.2 thresholds.

The agent may run this against a `LLM_BACKEND=fake` service for a CPU-only
smoke (no Ollama). Against a real release it is the T3 "replay drift traffic"
step of the incident runbook.

Deterministic: `--seed` shuffles the record order and `--n` takes a prefix, so
a given (dataset, n, seed) always replays the same requests.

Usage:
    .venv/bin/python scripts/replay_traffic.py \
        --dataset eval/drift_v1.jsonl --n 40 --seed 11 \
        --base-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parent.parent


def load_dataset(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def select(records: list[dict[str, Any]], n: int, seed: int) -> list[dict[str, Any]]:
    """Deterministic (seed) shuffle, then take the first `n` (all if n<=0)."""
    rng = random.Random(seed)
    order = records[:]
    rng.shuffle(order)
    return order if n <= 0 else order[:n]


def replay_one(
    client: httpx.Client, base_url: str, rec: dict[str, Any], timeout: float
) -> dict[str, Any]:
    body = {"text": rec["text"], "document_id": rec.get("id")}
    t0 = time.perf_counter()
    out: dict[str, Any] = {"id": rec.get("id"), "ok": False}
    try:
        resp = client.post(f"{base_url}/predict", json=body, timeout=timeout)
        out["http_status"] = resp.status_code
        if resp.status_code == 200:
            data = resp.json()
            out["ok"] = True
            out["department"] = data.get("department")
            out["doc_type"] = data.get("doc_type")
            out["needs_review"] = data.get("needs_review")
        else:
            try:
                out["error_code"] = resp.json().get("error", {}).get("code")
            except (json.JSONDecodeError, AttributeError):
                out["error_code"] = f"http_{resp.status_code}"
    except httpx.HTTPError as e:
        out["error_code"] = type(e).__name__
    out["latency_s"] = round(time.perf_counter() - t0, 4)
    return out


def routing_accuracy(results: list[dict[str, Any]], records: list[dict[str, Any]]) -> float | None:
    """Compare replayed department against the record's gold department."""
    gold = {r.get("id"): (r.get("expected") or {}).get("department") for r in records}
    pairs = [
        (res["department"], gold.get(res["id"]))
        for res in results
        if res["ok"] and gold.get(res["id"])
    ]
    if not pairs:
        return None
    correct = sum(1 for pred, g in pairs if pred == g)
    return correct / len(pairs)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dataset", default="eval/drift_v1.jsonl")
    ap.add_argument("--n", type=int, default=0, help="number of records to replay (0 = all)")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--out", default="artifacts/monitoring/replay_summary.json")
    a = ap.parse_args()

    ds_path = REPO / a.dataset
    if not ds_path.is_file():
        print(f"replay: missing dataset {ds_path}", file=sys.stderr)
        return 2
    records = load_dataset(ds_path)
    chosen = select(records, a.n, a.seed)

    print(f"replay: {len(chosen)} of {len(records)} records -> {a.base_url}")
    results: list[dict[str, Any]] = []
    with httpx.Client() as client:
        for rec in chosen:
            results.append(replay_one(client, a.base_url, rec, a.timeout))

    n_ok = sum(1 for r in results if r["ok"])
    n_err = len(results) - n_ok
    lat = sorted(r["latency_s"] for r in results)
    p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else None
    acc = routing_accuracy(results, records)

    summary = {
        "dataset": a.dataset,
        "n_replayed": len(results),
        "n_ok": n_ok,
        "n_error": n_err,
        "errors": [r.get("error_code") for r in results if not r["ok"]],
        "routing_accuracy": round(acc, 4) if acc is not None else None,
        "latency_p95_s": p95,
        "note": (
            "service wrote these to logs/requests.jsonl; run "
            "`make monitor` (monitoring/report.py) to score the §14.2 signals"
        ),
    }
    out_path = REPO / a.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"replay: {n_ok} ok, {n_err} error")
    if acc is not None:
        print(f"replay: routing accuracy vs gold = {acc:.3f}")
    if p95 is not None:
        print(f"replay: latency p95 = {p95:.3f}s")
    print(f"replay: summary -> {a.out}")
    return 0 if n_err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
