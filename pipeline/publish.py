"""Publish step (PLAN.md §11, §8.4, P7): promote a gated run to the registry.

Pure CPU + MLflow (no inference). Given a run key it:
  1. resolves the release config from the run dir,
  2. refuses a dirty tree (over `app pipeline configs prompts eval`),
  3. re-checks the signed gate report — refuses unless `status == passed`
     (skipped only for an explicit `--bootstrap` seed),
  4. logs the pyfunc release bundle and registers `intake-pipeline`,
  5. moves the aliases (`previous ← production`, `production ← new`),
  6. atomically rewrites `releases/current.json` and appends `history.jsonl`.

Idempotent: publishing a run key that is already registered reports
"already published" and changes nothing.

Bootstrap: `--bootstrap` seeds the FIRST release (the reference baseline) without
a gate requirement. It is only valid while no production release exists, so it
cannot be used to bypass the gate later.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from app.core.pyfunc import (  # noqa: E402
    ARTIFACT_CONFIG,
    ARTIFACT_PROMPTS,
    ARTIFACT_SCHEMA,
    ARTIFACT_TAXONOMY,
    IntakePyfunc,
)
from pipeline import releases as R  # noqa: E402

REGISTERED_MODEL = "intake-pipeline"
CODE_DIRS = ("app", "pipeline", "configs", "prompts", "eval")


class PublishRefused(Exception):
    """Raised when publish must refuse (failed gate, dirty tree, bootstrap guard)."""


def is_dirty() -> bool:
    """True if the code-bearing dirs have uncommitted changes (PLAN §8.4)."""
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--", *CODE_DIRS],
            capture_output=True, text=True, cwd=REPO, timeout=30,
        )
        return out.returncode == 0 and bool(out.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return False  # no git / not a repo -> cannot be dirty


def _gate_report(run_dir: Path) -> dict[str, Any]:
    """Load + verify the signed gate report (PLAN §6: publish re-checks it).

    The signature is the pair of canonical sha256s written by `validate`:
      - `metrics_sha256` must match the run's current `metrics.json`
      - `gate_sha256`    must match the current `configs/gate.yaml`
    So a report cannot be reused against edited metrics or a loosened gate.
    """
    from pipeline.validate import _canonical_sha256

    p = run_dir / "gate_report.json"
    if not p.is_file():
        raise PublishRefused(f"no gate_report.json in {run_dir} (run validate first)")
    report = json.loads(p.read_text(encoding="utf-8"))

    metrics_path = run_dir / "metrics.json"
    if not metrics_path.is_file():
        raise PublishRefused(f"no metrics.json in {run_dir}")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    if report.get("metrics_sha256") != _canonical_sha256(metrics):
        raise PublishRefused(
            "gate report signature invalid: metrics_sha256 does not match "
            "the run's current metrics.json (re-run validate)"
        )

    gate_path = REPO / "configs" / "gate.yaml"
    if gate_path.is_file():
        import yaml

        gate_cfg = yaml.safe_load(gate_path.read_text(encoding="utf-8"))
        if report.get("gate_sha256") != _canonical_sha256(gate_cfg):
            raise PublishRefused(
                "gate report signature invalid: gate_sha256 does not match the "
                "current configs/gate.yaml (gate changed after validate)"
            )
    return report


def _find_version_by_run_key(client: Any, run_key: str) -> Any | None:
    """The registered model version tagged with this run_key, if any."""
    try:
        client.get_registered_model(REGISTERED_MODEL)
    except Exception:  # noqa: BLE001 — not registered yet
        return None
    for mv in client.search_model_versions(f"name='{REGISTERED_MODEL}'"):
        tags = mv.tags or {}
        if tags.get("run_key") == run_key:
            return mv
    return None


def _log_bundle(
    client: Any,
    cfg: dict[str, Any],
    run_dir: Path,
    *,
    run_key: str,
    release_id: str,
    eval_version: str,
    gate_status: str,
    bootstrap: bool,
    mlflow_uri: str | None,
) -> int:
    """Log the pyfunc bundle as a new registered model version. Returns the version."""
    import mlflow
    import mlflow.pyfunc as pyfunc

    if mlflow_uri:
        mlflow.set_tracking_uri(mlflow_uri)

    import tempfile

    prompt_dir = REPO / cfg["prompt"]["dir"]
    taxonomy = REPO / "configs" / "taxonomy.yaml"
    schema_path = run_dir / "schema.json"
    if not schema_path.is_file():
        # evaluate's log_run normally writes this; fall back to a temp file so we
        # never pollute the repo tree.
        from app.core.schemas import LLMOutputV1, llm_json_schema

        fd, tmp_schema = tempfile.mkstemp(suffix=".json", prefix="publish_schema_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(llm_json_schema(LLMOutputV1), ensure_ascii=False, indent=2))
        schema_path = Path(tmp_schema)

    mv = pyfunc.log_model(
        artifact_path="pipeline",
        python_model=IntakePyfunc(cfg),
        artifacts={
            ARTIFACT_CONFIG: str(REPO / "configs" / "releases" / f"{release_id}.yaml"),
            ARTIFACT_PROMPTS: str(prompt_dir),
            ARTIFACT_SCHEMA: str(schema_path),
            ARTIFACT_TAXONOMY: str(taxonomy) if taxonomy.is_file() else None,
        },
        registered_model_name=REGISTERED_MODEL,
    )
    # log_model with a registered name returns a ModelInfo; the new version is
    # `registered_model_version` (an int).
    version = mv.registered_model_version
    for k, v in {
        "run_key": run_key,
        "eval_version": eval_version,
        "release_id": release_id,
        "gate_status": gate_status,
        "bootstrap": str(bootstrap).lower(),
    }.items():
        client.set_model_version_tag(REGISTERED_MODEL, version, k, v)
    return version


def _move_aliases(client: Any, new_version: int) -> int | None:
    """previous ← production, production ← new. Returns the old production version."""
    old_prod: int | None = None
    try:
        cur = client.get_model_version_by_alias(REGISTERED_MODEL, "production")
        old_prod = cur.version
    except Exception:  # noqa: BLE001 — no production alias yet (first publish)
        old_prod = None
    if old_prod is not None:
        client.set_registered_model_alias(REGISTERED_MODEL, "previous", old_prod)
    client.set_registered_model_alias(REGISTERED_MODEL, "production", new_version)
    return old_prod


def _current_payload(
    *,
    release_id: str,
    version: int,
    run_key: str,
    eval_version: str,
    lin: dict[str, Any],
    cfg: dict[str, Any],
    gate_report: dict[str, Any] | None,
    bootstrap: bool,
    previous: dict[str, Any] | None,
    mlflow_run_id: str | None,
) -> dict[str, Any]:
    gate_sha = None
    if gate_report is not None:
        # sha256 of the canonical gate report content (matches validate.py)
        gate_sha = hashlib.sha256(
            json.dumps(gate_report, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":")).encode()
        ).hexdigest()
    return {
        "release_id": release_id,
        "registered_model": REGISTERED_MODEL,
        "model_version": version,
        "mlflow_run_id": mlflow_run_id,
        "run_key": run_key,
        "eval_version": eval_version,
        "gate_report_sha256": gate_sha,
        "gate_status": (gate_report or {}).get("status"),
        "bootstrap": bootstrap,
        "model": {
            "provider": cfg.get("model", {}).get("provider", "ollama"),
            "name": cfg.get("model", {}).get("name"),
            "digest": lin.get("model_digest"),
        },
        "prompt_version": cfg.get("prompt", {}).get("version"),
        "schema_version": cfg.get("schema_version"),
        "git_sha": lin.get("git_sha"),
        "code_sha256": lin.get("code_sha256"),
        "published_at": R.utc_now(),
        "previous": previous,
    }


def publish(
    run_key: str,
    *,
    profile: str = "release",
    bootstrap: bool = False,
    mlflow_uri: str | None = None,
    allow_dirty: bool = False,
) -> str:
    """Publish the run. Returns one of: published | already_published | refused:<reason>."""
    import mlflow

    run_dir = R.RUNS / run_key
    if not (run_dir / "lineage.json").is_file():
        raise PublishRefused(f"run dir not found: {run_dir}")

    release_id, cfg = R.resolve_release(run_dir)
    lin = json.loads((run_dir / "lineage.json").read_text(encoding="utf-8"))
    eval_version = lin.get("eval_version", "")

    # 1. dirty-tree guard (over code dirs only)
    if is_dirty() and not allow_dirty:
        raise PublishRefused(
            "working tree is dirty over " + " ".join(CODE_DIRS)
            + " — commit first (or pass allow_dirty for tests)"
        )

    # 2. bootstrap guard + gate check
    current = R.load_current()
    gate_report: dict[str, Any] | None = None
    if bootstrap:
        if current is not None:
            raise PublishRefused(
                "bootstrap is only valid before any production release exists "
                f"(current={current.get('release_id')})"
            )
        gate_status = "bootstrap"
    else:
        gate_report = _gate_report(run_dir)
        if gate_report.get("status") != "passed":
            raise PublishRefused(
                f"gate report status={gate_report.get('status')!r} (profile={profile}); "
                "publish refuses a non-passed gate"
            )
        gate_status = "passed"

    client = mlflow.MlflowClient()

    # 3. idempotency: already registered under this run_key?
    existing = _find_version_by_run_key(client, run_key)
    if existing is not None:
        print(f"[publish] already published: {release_id} run_key={run_key} "
              f"version={existing.version} — no changes made")
        return "already_published"

    # 4. log bundle + register
    version = _log_bundle(
        client, cfg, run_dir,
        run_key=run_key, release_id=release_id, eval_version=eval_version,
        gate_status=gate_status, bootstrap=bootstrap, mlflow_uri=mlflow_uri,
    )

    # 5. alias moves
    old_prod = _move_aliases(client, version)

    # 6. pointer + history
    previous = None
    if old_prod is not None:
        try:
            prev_mv = client.get_model_version(REGISTERED_MODEL, old_prod)
            pt = prev_mv.tags or {}
            previous = {
                "release_id": pt.get("release_id"),
                "model_version": old_prod,
                "run_key": pt.get("run_key"),
            }
        except Exception:  # noqa: BLE001
            previous = {"model_version": old_prod}

    mlflow_run_id = None
    id_file = run_dir / "mlflow_run_id.json"
    if id_file.is_file():
        mlflow_run_id = json.loads(id_file.read_text(encoding="utf-8")).get("run_id")

    payload = _current_payload(
        release_id=release_id, version=version, run_key=run_key,
        eval_version=eval_version, lin=lin, cfg=cfg,
        gate_report=gate_report, bootstrap=bootstrap, previous=previous,
        mlflow_run_id=mlflow_run_id,
    )
    R.atomic_write_json(R.CURRENT, payload)
    R.append_history({
        "event": "bootstrap" if bootstrap else "publish",
        "release_id": release_id,
        "model_version": version,
        "run_key": run_key,
        "eval_version": eval_version,
        "gate_status": gate_status,
        "previous_release_id": (previous or {}).get("release_id"),
        "at": payload["published_at"],
    })
    print(f"[publish] {release_id} run_key={run_key} version={version} "
          f"{'(bootstrap)' if bootstrap else f'(gate={gate_status})'} -> production")
    return "published"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-key", required=True)
    ap.add_argument("--profile", default="release")
    ap.add_argument("--bootstrap", action="store_true",
                    help="seed the first release without a gate (only before any production)")
    ap.add_argument("--mlflow-uri", default=None)
    ap.add_argument("--allow-dirty", action="store_true",
                    help="bypass the dirty-tree guard (tests only)")
    a = ap.parse_args()
    try:
        publish(
            a.run_key, profile=a.profile, bootstrap=a.bootstrap,
            mlflow_uri=a.mlflow_uri or os.environ.get("MLFLOW_TRACKING_URI"),
            allow_dirty=a.allow_dirty,
        )
    except PublishRefused as e:
        print(f"[publish] REFUSED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
