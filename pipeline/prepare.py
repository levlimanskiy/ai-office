"""Шаг prepare: вычисляет run key для релиза + eval

Контракт для Airflow DAG: весь лог идёт в **stderr**; единственное, что
пишется в stdout, — это run key, последней строкой (BashOperator передаёт
последнюю строку stdout в XCom для downstream-задач)

Только CPU при LLM_BACKEND=fake (без вызова Ollama). С live-бэкендом читает
digest модели из read-only метаданных Ollama, чтобы ключ совпадал с тем,
который сгенерирует evaluate
"""

from __future__ import annotations

import argparse
import json
import sys

from pipeline.evaluate import RUNS, build_lineage_for


def prepare(release_id: str, eval_version: str) -> str:
    lin, key, cfg, _model = build_lineage_for(release_id, eval_version)
    run_dir = RUNS / key
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "lineage.json").write_text(
        json.dumps(lin, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[prepare] release={cfg['release_id']} eval={eval_version} "
          f"key={key} dir={run_dir}", file=sys.stderr)
    return key


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--release", default="v1-baseline")
    ap.add_argument("--eval", dest="eval_version", default="eval_v1")
    a = ap.parse_args()
    key = prepare(a.release, a.eval_version)
    print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
