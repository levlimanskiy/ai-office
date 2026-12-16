"""Rollback step (PLAN.md §14.4, P7): flip production back to a prior release.

CPU half of the runbook: MLflow alias flip + `releases/current.json` pointer
rewrite + `history.jsonl` event. The Docker recreate + smoke test (runbook
steps 4-6) is the H9 handoff — this module does NOT touch Docker.

Alias semantics after a rollback (PLAN §14.4 step 2):
  - `production` -> the release we rolled back to
  - `previous`   -> the bad release (kept for forensics)
  - the bad version is tagged `status=rolled_back`

Idempotent: rolling back to a release that is already production is a no-op.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from pipeline import releases as R  # noqa: E402
from pipeline.publish import REGISTERED_MODEL  # noqa: E402


class RollbackRefused(Exception):
    """Raised when rollback must refuse (no target, bad gate, missing version)."""


def _resolve_target(current: dict[str, Any], to: str | None) -> dict[str, Any]:
    """Resolve the rollback target to {release_id, model_version, run_key, event}."""
    if to:
        rid = to
    else:
        prev = current.get("previous")
        if not prev or not prev.get("release_id"):
            raise RollbackRefused("no previous release recorded in current.json")
        rid = prev["release_id"]

    ev = R.latest_event_for(rid)
    if ev is None:
        raise RollbackRefused(f"no publish/bootstrap event for {rid!r} in history.jsonl")
    return {
        "release_id": rid,
        "model_version": ev.get("model_version"),
        "run_key": ev.get("run_key"),
        "event": ev.get("event"),  # "publish" | "bootstrap"
    }


def _verify_target(target: dict[str, Any]) -> None:
    """The target's run dir must exist; its gate must have passed (unless bootstrap)."""
    run_key = target.get("run_key")
    if not run_key:
        raise RollbackRefused("target has no run_key recorded in history")
    run_dir = R.RUNS / run_key
    if not (run_dir / "lineage.json").is_file():
        raise RollbackRefused(f"target run dir not found: {run_dir}")

    if target.get("event") == "bootstrap":
        return  # a bootstrap seed is a valid rollback target (no gate requirement)

    gr = run_dir / "gate_report.json"
    if not gr.is_file():
        raise RollbackRefused("target has no gate_report.json (and was not a bootstrap)")
    status = json.loads(gr.read_text(encoding="utf-8")).get("status")
    if status != "passed":
        raise RollbackRefused(f"target gate report status={status!r} (not passed)")


def _verify_mlflow_version(client: Any, version: int) -> None:
    try:
        client.get_model_version(REGISTERED_MODEL, version)
    except Exception:  # noqa: BLE001
        raise RollbackRefused(f"MLflow model version {version} not found") from None


def rollback(
    *,
    to: str | None = None,
    reason: str = "",
    operator: str = "agent",
    mlflow_uri: str | None = None,
) -> str:
    """Roll back production to `to` (or the previous release). Returns a status string."""
    import mlflow

    current = R.load_current()
    if current is None:
        raise RollbackRefused("no production release to roll back from")

    target = _resolve_target(current, to)
    target_rid = target["release_id"]

    # idempotency: already on the target?
    if current.get("release_id") == target_rid:
        print(f"[rollback] already on {target_rid} — no changes made")
        return "already_current"

    _verify_target(target)

    client = mlflow.MlflowClient()
    if mlflow_uri:
        mlflow.set_tracking_uri(mlflow_uri)

    bad_version = current.get("model_version")
    target_version = target.get("model_version")
    if target_version is None:
        raise RollbackRefused("target has no model_version recorded in history")
    _verify_mlflow_version(client, target_version)

    # alias flip (PLAN §14.4 step 2): production <- target, previous <- bad (forensics)
    client.set_registered_model_alias(REGISTERED_MODEL, "production", target_version)
    if bad_version is not None:
        client.set_registered_model_alias(REGISTERED_MODEL, "previous", bad_version)
        client.set_model_version_tag(REGISTERED_MODEL, bad_version, "status", "rolled_back")

    # pointer rewrite: target becomes current; the bad release becomes `previous`
    new_previous = {
        "release_id": current.get("release_id"),
        "model_version": bad_version,
        "run_key": current.get("run_key"),
    }
    payload = dict(current)
    payload.update({
        "release_id": target_rid,
        "model_version": target_version,
        "run_key": target.get("run_key"),
        "rolled_back_from": current.get("release_id"),
        "rollback_reason": reason,
        "operator": operator,
        "rolled_back_at": R.utc_now(),
        "previous": new_previous,
    })
    R.atomic_write_json(R.CURRENT, payload)
    R.append_history({
        "event": "rollback",
        "release_id": target_rid,
        "model_version": target_version,
        "run_key": target.get("run_key"),
        "rolled_back_from": current.get("release_id"),
        "reason": reason,
        "operator": operator,
        "at": payload["rolled_back_at"],
    })
    print(
        f"[rollback] production {current.get('release_id')} -> {target_rid} "
        f"(version {target_version}); bad version {bad_version} tagged rolled_back"
    )
    return "rolled_back"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--to", default=None,
                    help="release_id to roll back to (default: the previous release)")
    ap.add_argument("--reason", default="", help="why (recorded in history.jsonl)")
    ap.add_argument("--operator", default=os.environ.get("USER", "agent"))
    ap.add_argument("--mlflow-uri", default=None)
    a = ap.parse_args()
    try:
        rollback(
            to=a.to, reason=a.reason, operator=a.operator,
            mlflow_uri=a.mlflow_uri or os.environ.get("MLFLOW_TRACKING_URI"),
        )
    except RollbackRefused as e:
        print(f"[rollback] REFUSED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
