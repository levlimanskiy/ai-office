"""Prepare step (PLAN.md §12, P7): compute the run key for a release + eval.

Contract for the Airflow DAG: all logging goes to **stderr**; the **only** thing
written to stdout is the run key, as the last line (BashOperator pushes the last
stdout line to XCom for the downstream tasks).

CPU-only when `LLM_BACKEND=fake` (no Ollama call). With a live backend it reads
the model digest from Ollama's read-only metadata endpoints so the key matches
the one `evaluate` will produce.
"""

from __future__ import annotations

import argparse
import json
import sys

from pipeline.evaluate import RUNS, build_lineage_for


def prepare(release_id: str, eval_version: str) -> str:
    """Return the run key for (release_id, eval_version). Logs to stderr only.

    Also creates ``artifacts/runs/<key>/lineage.json`` so the downstream
    ``evaluate --run-key`` (DAG mode) can resolve the run dir. The dir is
    deliberately NOT complete (no metrics.json / predictions.jsonl yet), so
    ``evaluate`` runs inference and fills those in.
    """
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
    # stdout: ONLY the key (last line), per the DAG XCom contract.
    print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
