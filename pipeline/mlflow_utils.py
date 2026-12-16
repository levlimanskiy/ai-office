"""MLflow helpers (PLAN.md §11): params, metrics, tags, artifacts, run naming.

Experiments: `intake-model-selection` (P4), `intake-release` (P6), `intake-drift` (P12).
Run name: `<release_id>__<eval_version>__<run_key>`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import mlflow

EXPERIMENTS = ("intake-model-selection", "intake-release", "intake-drift")


def _flatten_metrics(metrics: dict[str, Any], prefix: str = "") -> dict[str, float]:
    """Flatten nested metric dicts into MLflow-safe scalar metric names."""
    out: dict[str, float] = {}
    for k, v in metrics.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten_metrics(v, prefix=f"{name}."))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[name] = float(v)
    return out


def _log_artifacts(run_dir: Path, extra: dict[str, Path | None]) -> None:
    for f in sorted(run_dir.iterdir()):
        if f.is_file():
            mlflow.log_artifact(str(f))
    for name, p in extra.items():
        if p is not None and p.exists():
            mlflow.log_artifact(str(p), artifact_path=name)


def log_run(
    *,
    cfg: dict[str, Any],
    model_name: str,
    eval_version: str,
    key: str,
    run_dir: Path,
    lin: dict[str, Any],
    metrics: dict[str, Any],
    repeat: int,
    experiment: str = "intake-model-selection",
    rerun_of: str | None = None,
    mlflow_uri: str | None = None,
) -> str:
    """Log one evaluate run to MLflow. Returns the MLflow run id."""
    if mlflow_uri:
        mlflow.set_tracking_uri(mlflow_uri)
    mlflow.set_experiment(experiment)

    repo = Path(__file__).resolve().parent.parent
    prompt_dir = repo / cfg["prompt"]["dir"]
    from app.core.schemas import LLMOutputV1, llm_json_schema

    with mlflow.start_run(run_name=f"{cfg['release_id']}__{eval_version}__{key}") as run:
        # --- params -----------------------------------------------------------
        mlflow.log_param("model_name", model_name)
        mlflow.log_param("pipeline", cfg.get("pipeline"))
        mlflow.log_param("prompt_version", cfg["prompt"]["version"])
        mlflow.log_param("schema_version", cfg["schema_version"])
        mlflow.log_param("repeat", repeat)
        for k, v in cfg.get("options", {}).items():
            mlflow.log_param(f"option.{k}", v)
        for k, v in cfg.get("input", {}).items():
            mlflow.log_param(f"input.{k}", v)
        mlflow.log_param("repair.max_retries", cfg.get("repair", {}).get("max_retries", 0))

        # --- metrics ----------------------------------------------------------
        flat = _flatten_metrics(metrics)
        for name, value in flat.items():
            mlflow.log_metric(name, value)

        # --- tags (lineage, §8.4 / §11) ---------------------------------------
        tag_map = {
            "release_id": cfg["release_id"],
            "run_key": key,
            "eval_version": eval_version,
            "git_sha": lin.get("git_sha"),
            "git_dirty": "false",  # no git repo; content hash used instead
            "code_sha256": lin.get("code_sha256"),
            "eval_sha256": lin.get("eval_sha256"),
            "dev_sha256": lin.get("dev_sha256"),
            "prompt_sha256": lin.get("prompt_sha256"),
            "schema_sha256": lin.get("schema_sha256"),
            "gate_sha256": lin.get("gate_sha256"),
            "release_config_sha256": lin.get("release_config_sha256"),
            "model_digest": lin.get("model_digest"),
            "ollama_version": lin.get("ollama_version"),
            "python_version": lin.get("python_version"),
            "seed": lin.get("seed"),
            "host": lin.get("host"),
            "started_at": lin.get("started_at"),
        }
        if rerun_of:
            tag_map["rerun_of"] = rerun_of
        for k, v in tag_map.items():
            if v is not None:
                mlflow.set_tag(k, str(v))

        # --- artifacts ---------------------------------------------------------
        schema_path = run_dir / "schema.json"
        if not schema_path.exists():
            schema_path.write_text(
                json.dumps(llm_json_schema(LLMOutputV1), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        _log_artifacts(run_dir, {
            "prompts": prompt_dir,
            "requirements.freeze.txt": repo / "requirements-pipeline.txt",
        })

    (run_dir / "mlflow_run_id.json").write_text(
        json.dumps({"run_id": run.info.run_id, "experiment": experiment}), encoding="utf-8"
    )
    return run.info.run_id
