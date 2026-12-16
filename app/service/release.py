"""Release loading at startup (PLAN.md §13).

The release is resolved ONCE from the pointer (`RELEASE_POINTER`, default
`releases/current.json`, written by `pipeline/publish.py` in P7) plus the
referenced release config. Startup fails loudly if either is missing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ReleaseLoadError(RuntimeError):
    """The release pointer or its config is missing/invalid — fail loudly."""


@dataclass(frozen=True)
class ReleaseInfo:
    release_id: str
    model_version: str | None
    mlflow_run_id: str | None
    run_key: str | None
    prompt_version: str | None
    schema_version: str | None
    model_name: str
    model_digest: str | None
    git_sha: str | None
    gate_status: str | None
    bootstrap: bool
    cfg: dict[str, Any] = field(repr=False)


def load_release(pointer: Path) -> ReleaseInfo:
    if not pointer.is_file():
        raise ReleaseLoadError(
            f"release pointer not found: {pointer} — run `make release` (P7) first"
        )
    try:
        data = json.loads(pointer.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ReleaseLoadError(f"release pointer is not valid JSON: {pointer}") from e

    release_id = data.get("release_id")
    if not isinstance(release_id, str) or not release_id:
        raise ReleaseLoadError(f"release pointer has no release_id: {pointer}")

    cfg_path = Path("configs/releases") / f"{release_id}.yaml"
    if not cfg_path.is_file():
        raise ReleaseLoadError(f"release config not found: {cfg_path}")
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}

    model = data.get("model") or {}
    return ReleaseInfo(
        release_id=release_id,
        model_version=data.get("model_version"),
        mlflow_run_id=data.get("mlflow_run_id"),
        run_key=data.get("run_key"),
        prompt_version=data.get("prompt_version"),
        schema_version=data.get("schema_version"),
        model_name=model.get("name", ""),
        model_digest=model.get("digest"),
        git_sha=data.get("git_sha"),
        gate_status=data.get("gate_status"),
        bootstrap=bool(data.get("bootstrap", False)),
        cfg=cfg,
    )
