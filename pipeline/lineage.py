from __future__ import annotations

import hashlib
import json
import platform
import socket
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
CODE_DIRS = ("app", "pipeline", "configs", "prompts", "eval")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_sha256(root: Path = REPO) -> str:
    h = hashlib.sha256()
    files: list[Path] = []
    for d in CODE_DIRS:
        base = root / d
        if base.is_dir():
            files.extend(p for p in base.rglob("*") if p.is_file())
    for p in sorted(files, key=lambda q: q.relative_to(root).as_posix()):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def prompt_sha256(prompt_dir: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(prompt_dir.rglob("*"), key=lambda q: q.name):
        if p.is_file():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def schema_sha256(schema: dict) -> str:
    blob = json.dumps(schema, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def run_key(parts: dict) -> str:
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def _gpu_info() -> dict[str, Any] | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
             "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10,
        )
        if out.returncode != 0:
            return None
        name, driver, mem = [x.strip() for x in out.stdout.split(",")]
        return {"name": name, "driver_version": driver, "memory_total": mem}
    except (OSError, subprocess.TimeoutExpired):
        return None


def vram_used_mb() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
        )
        if out.returncode != 0:
            return None
        return int(out.stdout.strip().splitlines()[0])
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def collect_lineage(
    *,
    command: list[str],
    release_config: Path,
    prompt_dir: Path,
    schema: dict,
    eval_version: str,
    eval_path: Path,
    dev_path: Path | None,
    gate_path: Path | None,
    seed: int,
    options: dict,
    model_name: str,
    model_digest: str | None = None,
    ollama_version: str | None = None,
) -> dict[str, Any]:
    return {
        "git_sha": None,
        "code_sha256": code_sha256(),
        "python_version": platform.python_version(),
        "requirements_sha256": sha256_file(REPO / "requirements-pipeline.txt"),
        "command": command,
        "release_config_sha256": sha256_file(release_config),
        "prompt_sha256": prompt_sha256(prompt_dir),
        "schema_sha256": schema_sha256(schema),
        "eval_version": eval_version,
        "eval_sha256": sha256_file(eval_path),
        "dev_sha256": sha256_file(dev_path) if dev_path else None,
        "gate_sha256": sha256_file(gate_path) if gate_path else None,
        "seed": seed,
        "options": options,
        "ollama_version": ollama_version,
        "model_name": model_name,
        "model_digest": model_digest,
        "gpu": _gpu_info(),
        "host": socket.gethostname(),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def lineage_parts(lineage: dict[str, Any]) -> dict[str, Any]:
    return {
        "code_sha256": lineage["code_sha256"],
        "release_config_sha256": lineage["release_config_sha256"],
        "prompt_sha256": lineage["prompt_sha256"],
        "schema_sha256": lineage["schema_sha256"],
        "eval_version": lineage["eval_version"],
        "eval_sha256": lineage["eval_sha256"],
        "seed": lineage["seed"],
        "options": lineage["options"],
        "model_name": lineage["model_name"],
        "model_digest": lineage["model_digest"],
    }


def key_for(lineage: dict[str, Any]) -> str:
    return run_key(lineage_parts(lineage))


def is_complete(run_dir: Path) -> bool:
    core = ("lineage.json", "metrics.json", "predictions.jsonl")
    return all((run_dir / f).is_file() for f in core)
