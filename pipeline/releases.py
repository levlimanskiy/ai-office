"""Release records + pointer helpers (PLAN.md §8.4, §11, P7).

Owns the on-disk release state:
  - `releases/current.json`  — the pointer the service reads at startup
                               (written atomically via tmp + os.replace).
  - `releases/history.jsonl` — append-only audit log of publish/rollback events.

Also resolves a run dir back to its release config (by `release_id` when present,
else by `release_config_sha256` matched against `configs/releases/*.yaml`) so the
`--run-key` CLIs work on runs created before `release_id` was added to lineage.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent
RELEASES_DIR = REPO / "releases"
CURRENT = RELEASES_DIR / "current.json"
HISTORY = RELEASES_DIR / "history.jsonl"
RELEASES_CFG_DIR = REPO / "configs" / "releases"
RUNS = REPO / "artifacts" / "runs"


def atomic_write_json(path: Path, obj: dict[str, Any]) -> None:
    """Write JSON via tmp file + os.replace so readers never see a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def append_history(event: dict[str, Any]) -> None:
    """Append one event to history.jsonl (append-only, one JSON object per line)."""
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def load_history() -> list[dict[str, Any]]:
    if not HISTORY.exists():
        return []
    lines = HISTORY.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def load_current() -> dict[str, Any] | None:
    if not CURRENT.exists():
        return None
    return json.loads(CURRENT.read_text(encoding="utf-8"))


def latest_event_for(release_id: str) -> dict[str, Any] | None:
    """The latest publish/bootstrap event for `release_id` in history.jsonl.

    History is append-only, so the last matching event is the most recent.
    """
    best: dict[str, Any] | None = None
    for ev in load_history():
        if ev.get("event") in ("publish", "bootstrap") and ev.get("release_id") == release_id:
            best = ev
    return best


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_release(run_dir: Path) -> tuple[str, dict[str, Any]]:
    """Return (release_id, cfg) for a run dir.

    Prefers `lineage.release_id`; falls back to matching `release_config_sha256`
    against `configs/releases/*.yaml` (runs created before release_id was stored).
    """
    lin = json.loads((run_dir / "lineage.json").read_text(encoding="utf-8"))
    rid = lin.get("release_id")
    if rid:
        cfg = yaml.safe_load((RELEASES_CFG_DIR / f"{rid}.yaml").read_text(encoding="utf-8"))
        return rid, cfg

    target = lin.get("release_config_sha256")
    if not target:
        raise ValueError(f"run dir {run_dir} has no release_id or release_config_sha256")
    for p in sorted(RELEASES_CFG_DIR.glob("*.yaml")):
        if sha256_file(p) == target:
            cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
            return cfg["release_id"], cfg
    raise ValueError(f"no release config matches sha256 {target} (run {run_dir.name})")


def find_run_key(release_id: str, eval_version: str) -> str | None:
    """Find an existing run key for (release_id, eval_version), if any.

    Scans `artifacts/runs/*/lineage.json`. Used to resolve the key for an
    already-complete run without a live metadata call (CPU-only path).
    """
    cfg_path = RELEASES_CFG_DIR / f"{release_id}.yaml"
    if not cfg_path.exists():
        return None
    target = sha256_file(cfg_path)
    best: tuple[str, str] | None = None  # (started_at, key)
    for d in RUNS.iterdir() if RUNS.is_dir() else []:
        lin_path = d / "lineage.json"
        if not (d.is_dir() and lin_path.is_file()):
            continue
        try:
            lin = json.loads(lin_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if (lin.get("release_config_sha256") == target
                and lin.get("eval_version") == eval_version):
            started = lin.get("started_at", "")
            if best is None or started > best[0]:
                best = (started, d.name)
    return best[1] if best else None


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
