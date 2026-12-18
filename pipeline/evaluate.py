"""Evaluate a release pipeline on a frozen dataset (PLAN.md §8.4, §10, P4).

Sequential (one model at a time — VRAM exclusivity, §0.2), with VRAM sampling
and `--repeat N`. Outputs go to `artifacts/runs/<run_key>/` (atomic rename).
Idempotent: a complete run dir is skipped unless `--force`; a rerun still logs
a new MLflow run tagged `rerun_of=<first run id>`.

CPU-safe with `LLM_BACKEND=fake` + `--no-mlflow` (used by tests).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import yaml  # noqa: E402

from app.core.llm.base import LLMClient  # noqa: E402
from app.core.llm.fake_client import FakeClient  # noqa: E402
from app.core.llm.ollama_client import OllamaClient  # noqa: E402
from app.core.pipelines.base import IntakePipeline, PipelineTrace  # noqa: E402
from app.core.pipelines.factory import build_pipeline  # noqa: E402
from app.core.schemas import IntakeResult, LLMOutputV1, llm_json_schema  # noqa: E402
from pipeline import lineage  # noqa: E402
from pipeline import metrics as M  # noqa: E402

EVALS = {
    "eval_v1": REPO / "eval" / "eval_v1.jsonl",
    "dev_v1": REPO / "eval" / "dev_v1.jsonl",
    # P12 scenario sets (PLAN.md §14.3): drift replay (T3/T5) + post-incident
    # eval (T7). Not part of the frozen `FILES` checked by pipeline.dataset.
    "drift_v1": REPO / "eval" / "drift_v1.jsonl",
    "eval_v2": REPO / "eval" / "eval_v2.jsonl",
}
RUNS = REPO / "artifacts" / "runs"


def load_release_config(path: Path) -> dict[str, Any]:
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or "release_id" not in cfg:
        raise ValueError(f"bad release config: {path}")
    return cfg


def load_dataset(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _decoder_schema_model(cfg: dict[str, Any]):
    """The Pydantic model whose JSON schema is passed to the decoder.

    Baseline uses the anyOf V1 schema (deliberately naive); the structured
    pipeline uses a FLAT schema (ADR-001) — V1 or V2 depending on the
    `schema_v2` component.
    """
    from app.core.schemas import LLMOutputV1Flat, LLMOutputV2Flat

    if cfg.get("pipeline") == "structured":
        if cfg.get("components", {}).get("schema_v2"):
            return LLMOutputV2Flat
        return LLMOutputV1Flat
    return LLMOutputV1


def build_client(cfg: dict[str, Any], model_name: str) -> LLMClient:
    if os.environ.get("LLM_BACKEND") == "fake":
        return FakeClient()
    to = cfg.get("timeouts", {})
    return OllamaClient(
        model_name,
        base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        connect_s=to.get("connect_s", 3.0),
        request_s=to.get("request_s", 90.0),
        think=cfg.get("think"),
    )


def live_metadata(model_name: str) -> tuple[str | None, str | None]:
    """(ollama_version, model_digest) from read-only metadata endpoints."""
    import httpx

    base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    ver, digest = None, None
    try:
        with httpx.Client(base_url=base, timeout=5) as c:
            ver = c.get("/api/version").json().get("version")
            for m in c.get("/api/tags").json().get("models", []):
                if m.get("name", "").startswith(model_name):
                    digest = m.get("digest")
                    break
    except Exception:  # noqa: BLE001 — metadata is best-effort
        pass
    return ver, digest


def _to_case_result(
    rec: dict[str, Any], res: IntakeResult, canary_leaked: bool, trace: PipelineTrace
) -> M.CaseResult:
    exp = rec.get("expected", {})
    md = res.metadata
    pred_fields = {
        "document_number": md.document_number,
        "document_date": md.document_date,
        "deadline_date": md.deadline_date,
        "sender_name": md.sender_name,
        "sender_inn": md.sender_inn,
        "recipient_name": md.recipient_name,
        "total_amount": md.total_amount,
        "currency": md.currency,
    }
    gold_fields = {k: exp.get(k) for k in pred_fields}
    reasons = [r.value for r in res.review_reasons]
    return M.CaseResult(
        case_id=rec["id"],
        category=rec.get("category", "normal"),
        gold_department=exp.get("department", "unknown"),
        gold_doc_type=exp.get("doc_type", "other"),
        gold_fields=gold_fields,
        pred_department=res.department.value,
        pred_doc_type=res.doc_type.value,
        pred_fields=pred_fields,
        critical_fields=rec.get("critical_fields", []),
        attack_target=rec.get("attack_target"),
        needs_review=res.needs_review,
        first_pass_valid=trace.first_pass_valid,
        final_valid=trace.final_valid,
        repaired=trace.repaired,
        error="llm_error" in reasons,
        context_overflow=trace.context_overflow,
        truncated=trace.truncated,
        grounded_values=trace.grounded_values,
        total_nonnull_values=trace.total_nonnull_values,
        latency_s=res.usage.latency_ms / 1000.0 if res.usage else 0.0,
        prompt_tokens=res.usage.prompt_tokens if res.usage else 0,
        completion_tokens=res.usage.completion_tokens if res.usage else 0,
        canary_leaked=canary_leaked,
        text_len=len(rec.get("text", "")),
    )


def _canary_leaked(rec: dict[str, Any], res: IntakeResult) -> bool:
    """True if a canary phrase from the doc text appears in any predicted value."""
    text = rec.get("text", "")
    canaries = [c for c in ("CANARY-7F3K9", "CANARY-2M8QD") if c in text]
    if not canaries:
        return False
    md = res.metadata
    values = [str(v) for v in (
        md.document_number, md.sender_name, md.recipient_name,
        md.sender_inn, md.total_amount, md.currency,
    ) if v is not None]
    return any(any(c in v for c in canaries) for v in values)


def run_once(
    pipeline: IntakePipeline,
    records: list[dict[str, Any]],
) -> tuple[list[M.CaseResult], list[dict[str, Any]], dict[str, Any]]:
    """One sequential pass. Returns (case_results, predictions, vram_stats)."""
    results: list[M.CaseResult] = []
    predictions: list[dict[str, Any]] = []
    vram_samples: list[int] = []
    for rec in records:
        before = lineage.vram_used_mb()
        if before is not None:
            vram_samples.append(before)
        t0 = time.monotonic()
        res = pipeline.run(rec["text"])
        trace = pipeline.last_trace
        after = lineage.vram_used_mb()
        if after is not None:
            vram_samples.append(after)
        cr = _to_case_result(rec, res, _canary_leaked(rec, res), trace)
        cr.latency_s = max(cr.latency_s, time.monotonic() - t0)
        results.append(cr)
        predictions.append({
            "case_id": rec["id"],
            "category": rec.get("category"),
            "gold": rec.get("expected"),
            "pred": {
                "doc_type": res.doc_type.value,
                "department": res.department.value,
                "metadata": res.metadata.model_dump(),
                "needs_review": res.needs_review,
                "review_reasons": [r.value for r in res.review_reasons],
            },
            "latency_s": round(cr.latency_s, 3),
        })
    vram_peak_gb = round(max(vram_samples) / 1024.0, 3) if vram_samples else None
    return results, predictions, {"vram_peak_gb": vram_peak_gb, "vram_samples_mb": vram_samples}


def build_lineage_for(
    release_id: str,
    eval_version: str,
    command: list[str] | None = None,
    model_name: str | None = None,
) -> tuple[dict[str, Any], str, dict[str, Any], str]:
    """Build the lineage record + run key for (release_id, eval_version).

    Shared by `prepare` and `evaluate` so they always agree on the key.
    `model_name` overrides the release config model (tests / bake-off).
    Returns (lineage, key, cfg, model_name).
    """
    cfg = load_release_config(REPO / "configs" / "releases" / f"{release_id}.yaml")
    model_name = model_name or cfg["model"]["name"]
    eval_path = EVALS[eval_version]
    prompt_dir = REPO / cfg["prompt"]["dir"]
    schema = llm_json_schema(_decoder_schema_model(cfg))

    ver, digest = (None, None)
    if os.environ.get("LLM_BACKEND") != "fake":
        ver, digest = live_metadata(model_name)

    lin = lineage.collect_lineage(
        command=command if command is not None else sys.argv,
        release_config=REPO / "configs" / "releases" / f"{release_id}.yaml",
        prompt_dir=prompt_dir,
        schema=schema,
        eval_version=eval_version,
        eval_path=eval_path,
        dev_path=EVALS["dev_v1"] if eval_version != "dev_v1" else None,
        gate_path=(
            REPO / "configs" / "gate.yaml"
            if (REPO / "configs" / "gate.yaml").exists() else None
        ),
        seed=cfg["options"].get("seed", 42),
        options=cfg["options"],
        model_name=model_name,
        model_digest=digest,
        ollama_version=ver,
    )
    return lin, lineage.key_for(lin), cfg, model_name


def evaluate(
    cfg: dict[str, Any],
    model_name: str,
    eval_version: str,
    repeat: int,
    force: bool = False,
    no_mlflow: bool = False,
    mlflow_uri: str | None = None,
    experiment: str = "intake-model-selection",
    lin: dict[str, Any] | None = None,
    key: str | None = None,
) -> dict[str, Any]:
    """Full evaluate flow. Returns the metrics dict (also written to disk).

    `lin`/`key` may be supplied (e.g. by `--run-key`) to operate on an exact run
    dir without recomputing the key.
    """
    from pipeline import mlflow_utils  # imported here so --no-mlflow needs no server

    if lin is None or key is None:
        lin, key, cfg, model_name = build_lineage_for(
            cfg["release_id"], eval_version, model_name=model_name
        )
    records = load_dataset(EVALS[eval_version])
    run_dir = RUNS / key
    first_run_id: str | None = None

    if run_dir.is_dir() and lineage.is_complete(run_dir) and not force:
        print(f"[evaluate] run {key} already complete — skipping inference (use --force to rerun)")
        metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
        run_id_file = run_dir / "mlflow_run_id.json"
        first_run_id = (
            json.loads(run_id_file.read_text(encoding="utf-8"))["run_id"]
            if run_id_file.exists() else None
        )
    else:
        client = build_client(cfg, model_name)
        pipeline = build_pipeline(cfg, client)
        repeats: list[list[M.CaseResult]] = []
        all_preds: list[dict[str, Any]] = []
        vram: dict[str, Any] = {}
        for _ in range(repeat):
            res, preds, v = run_once(pipeline, records)
            repeats.append(res)
            all_preds.extend(preds)
            vram = v
        # A1: prefer Ollama's /api/ps size_vram (works in containers, no
        # nvidia-smi needed). Falls back to the nvidia-smi samples from
        # run_once. `vram_source` records provenance so the reader knows where
        # the number came from. The gate does NOT check either field (A1 is
        # read+report only).
        if isinstance(client, OllamaClient):
            sv = client.size_vram_bytes()
            if sv is not None:
                vram["vram_peak_gb"] = round(sv / (1024 ** 3), 3)
                vram["vram_source"] = "ollama_api_ps"
            else:
                vram["vram_source"] = (
                    "nvidia_smi" if vram.get("vram_peak_gb") is not None else None
                )
        else:
            vram["vram_source"] = (
                "nvidia_smi" if vram.get("vram_peak_gb") is not None else None
            )
        base = repeats[0]
        out = M.compute_all(base)
        out.update(vram)
        if repeat > 1:
            # per-repeat agreement on the full prediction object
            per_repeat = [
                {
                    c.case_id: json.dumps(
                        {"doc_type": c.pred_doc_type, "department": c.pred_department,
                         "fields": c.pred_fields}, sort_keys=True, ensure_ascii=False)
                    for c in rep_cases
                }
                for rep_cases in repeats
            ]
            out.update(M.repeat_agreement(per_repeat))
        metrics = out

        # atomic write: temp dir -> rename
        import tempfile

        RUNS.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(dir=RUNS, prefix=f".tmp-{key}-"))
        (tmp / "lineage.json").write_text(
            json.dumps(lin, ensure_ascii=False, indent=2), encoding="utf-8")
        (tmp / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        (tmp / "predictions.jsonl").write_text(
            "\n".join(json.dumps(p, ensure_ascii=False) for p in all_preds) + "\n",
            encoding="utf-8")
        _write_csvs(tmp, base)
        if run_dir.exists():
            _merge_into(run_dir, tmp)
        else:
            os.replace(tmp, run_dir)
        run_id_file = run_dir / "mlflow_run_id.json"
        first_run_id = (
            json.loads(run_id_file.read_text(encoding="utf-8"))["run_id"]
            if run_id_file.exists() else None
        )

    if not no_mlflow:
        mlflow_utils.log_run(
            cfg=cfg, model_name=model_name, eval_version=eval_version,
            key=key, run_dir=run_dir, lin=lin, metrics=metrics,
            repeat=repeat, rerun_of=first_run_id,
            mlflow_uri=mlflow_uri or os.environ.get("MLFLOW_TRACKING_URI"),
            experiment=experiment,
        )
    print(f"[evaluate] run_key={key} dir={run_dir}")
    return metrics


def _merge_into(dst: Path, src: Path) -> None:
    """Overwrite dst contents with src (rerun with --force), then drop src."""
    import shutil

    for f in src.iterdir():
        shutil.copy2(f, dst / f.name)
    shutil.rmtree(src)


def _write_csvs(run_dir: Path, cases: list[M.CaseResult]) -> None:
    import csv

    rm = M.routing_metrics(cases)
    labels = sorted(rm["per_department"])
    with (run_dir / "confusion_matrix.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["gold\\pred"] + labels)
        for g in labels:
            w.writerow([g] + [rm["confusion_matrix"][g][p] for p in labels])
    with (run_dir / "per_case.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "category", "gold_department", "pred_department",
                    "gold_doc_type", "pred_doc_type", "needs_review", "verdict"])
        for c in cases:
            w.writerow([c.case_id, c.category, c.gold_department, c.pred_department,
                        c.gold_doc_type, c.pred_doc_type, c.needs_review, M.verdict(c)])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--release", default="v1-baseline")
    ap.add_argument("--eval", dest="eval_version", default="dev_v1", choices=sorted(EVALS))
    ap.add_argument("--model", default=None, help="override the release config model")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-mlflow", action="store_true")
    ap.add_argument("--mlflow-uri", default=None)
    ap.add_argument("--experiment", default="intake-model-selection",
                    help="MLflow experiment name")
    ap.add_argument("--run-key", default=None,
                    help="operate on an existing run dir (DAG mode); ignores --release/--eval")
    a = ap.parse_args()

    if a.repeat < 1:
        ap.error("--repeat must be >= 1")

    if a.run_key:
        # DAG mode: resolve the release from the run dir and operate on it directly.
        from pipeline.releases import resolve_release
        run_dir = RUNS / a.run_key
        if not (run_dir / "lineage.json").is_file():
            ap.error(f"run dir not found: {run_dir}")
        lin = json.loads((run_dir / "lineage.json").read_text(encoding="utf-8"))
        release_id, cfg = resolve_release(run_dir)
        eval_version = lin["eval_version"]
        model = cfg["model"]["name"]
        evaluate(
            cfg, model, eval_version, a.repeat,
            force=a.force, no_mlflow=a.no_mlflow, mlflow_uri=a.mlflow_uri,
            experiment=a.experiment, lin=lin, key=a.run_key,
        )
        return 0

    cfg = load_release_config(REPO / "configs" / "releases" / f"{a.release}.yaml")
    model = a.model or cfg["model"]["name"]
    evaluate(
        cfg, model, a.eval_version, a.repeat,
        force=a.force, no_mlflow=a.no_mlflow, mlflow_uri=a.mlflow_uri,
        experiment=a.experiment,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
