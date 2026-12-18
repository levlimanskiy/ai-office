"""Quality gate (PLAN.md §10.2, §10.3).

Pure, deterministic pass/fail over a metrics dict, using the frozen
`configs/gate.yaml`. `evaluate_gate` is a pure function (unit-tested); the CLI
(`main`) reads a run's `metrics.json`, writes `gate_report.json`, logs the result
to the run's MLflow entry (tag `gate.status`, metric `gate_passed`), prints a
table, and exits 0 (passed) / 1 (failed).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

DEFAULT_GATE = REPO / "configs" / "gate.yaml"


def _canonical_sha256(obj: Any) -> str:
    blob = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def load_gate(path: Path = DEFAULT_GATE) -> dict[str, Any]:
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or "profiles" not in cfg:
        raise ValueError(f"bad gate config: {path}")
    return cfg


# Honest, non-gated metrics surfaced for context (Tier B / B3).
# `final_schema_valid_rate` is 1.0 by construction (coerce-to-null), so
# `first_pass_schema_valid_rate` is the real signal; the others are the
# sub-1.0 metrics that actually discriminate on eval_v1.
CONTEXT_METRICS = (
    "first_pass_schema_valid_rate",
    "extraction_micro_f1",
    "grounding_rate",
    "critical_field_accuracy",
)


@dataclass
class GateReport:
    status: str  # "passed" | "failed"
    profile: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    regression: list[dict[str, Any]] = field(default_factory=list)
    context: list[dict[str, Any]] = field(default_factory=list)
    metrics_sha256: str = ""
    gate_sha256: str = ""

    @property
    def passed(self) -> bool:
        return self.status == "passed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "profile": self.profile,
            "checks": self.checks,
            "regression": self.regression,
            "context": self.context,
            "metrics_sha256": self.metrics_sha256,
            "gate_sha256": self.gate_sha256,
        }


def _satisfies(value: float, op: str, threshold: float) -> bool:
    if op == ">=":
        return value >= threshold
    if op == "<=":
        return value <= threshold
    raise ValueError(f"unknown op: {op!r}")


def evaluate_gate(
    metrics: dict[str, Any],
    gate_cfg: dict[str, Any],
    profile: str,
    production_metrics: dict[str, Any] | None = None,
) -> GateReport:
    """Evaluate `metrics` against `gate_cfg[profile]`. Pure and deterministic."""
    prof = gate_cfg["profiles"].get(profile)
    if prof is None:
        raise ValueError(f"unknown gate profile: {profile!r}")

    checks: list[dict[str, Any]] = []
    all_ok = True
    for chk in prof.get("checks", []):
        metric = chk["metric"]
        op = chk["op"]
        threshold = float(chk["value"])
        value = metrics.get(metric)
        optional = bool(chk.get("optional", False))
        if value is None and optional:
            # Optional check (e.g. routing_macro_f1_long) skipped when the set
            # has no applicable cases — not a failure, just not measurable.
            ok = True
            note = "skipped (metric absent — no applicable cases)"
        else:
            ok = False if value is None else _satisfies(float(value), op, threshold)
            note = None
        all_ok = all_ok and ok
        entry = {
            "metric": metric,
            "value": None if value is None else float(value),
            "op": op,
            "threshold": threshold,
            "ok": ok,
            "primary": bool(chk.get("primary", False)),
        }
        if note:
            entry["note"] = note
        checks.append(entry)

    # Regression-vs-production: only when a production baseline is supplied.
    regression: list[dict[str, Any]] = []
    reg_rules = prof.get("regression_vs_production", [])
    if production_metrics is not None and reg_rules:
        for rule in reg_rules:
            if "metric" in rule:
                m = rule["metric"]
                max_drop = float(rule["max_drop"])
                cur = metrics.get(m)
                prod = production_metrics.get(m)
                if cur is None or prod is None:
                    ok = False
                    drop = None
                else:
                    drop = float(prod) - float(cur)
                    ok = drop <= max_drop
                regression.append({
                    "rule": "max_drop", "metric": m, "max_drop": max_drop,
                    "drop": drop, "ok": ok,
                })
                all_ok = all_ok and ok
            elif rule.get("rule") == "no_new_failures_on_tag":
                # Any check the production release passed must not newly fail.
                for chk in prof.get("checks", []):
                    m = chk["metric"]
                    prod_val = production_metrics.get(m)
                    if prod_val is None:
                        continue
                    prod_ok = _satisfies(float(prod_val), chk["op"], float(chk["value"]))
                    cur_val = metrics.get(m)
                    cur_ok = cur_val is not None and _satisfies(
                        float(cur_val), chk["op"], float(chk["value"]))
                    ok = (not prod_ok) or cur_ok
                    regression.append({
                        "rule": "no_new_failures_on_tag", "metric": m, "ok": ok,
                    })
                    all_ok = all_ok and ok

    # Surface the honest, non-gated metrics (B3): first_pass is the real schema
    # signal (final is 1.0 by construction); the rest are the sub-1.0 metrics
    # that actually discriminate on eval_v1.
    context = [
        {"metric": m, "value": None if metrics.get(m) is None else float(metrics[m])}
        for m in CONTEXT_METRICS
    ]

    return GateReport(
        status="passed" if all_ok else "failed",
        profile=profile,
        checks=checks,
        regression=regression,
        context=context,
        metrics_sha256=_canonical_sha256(metrics),
        gate_sha256=_canonical_sha256(gate_cfg),
    )


def write_report(report: GateReport, run_dir: Path) -> Path:
    out = run_dir / "gate_report.json"
    out.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
                   encoding="utf-8")
    return out


def log_gate_to_mlflow(
    report: GateReport, run_dir: Path, mlflow_uri: str | None = None
) -> bool:
    """Log gate.status / gate_passed to the run's existing MLflow entry.

    Returns True if logged. No-op (False) if there is no run id or MLflow is
    unavailable — the gate result is still on disk in gate_report.json.
    """
    id_file = run_dir / "mlflow_run_id.json"
    if not id_file.exists():
        return False
    run_id = json.loads(id_file.read_text(encoding="utf-8")).get("run_id")
    if not run_id:
        return False
    try:
        import mlflow

        if mlflow_uri:
            mlflow.set_tracking_uri(mlflow_uri)
        with mlflow.start_run(run_id=run_id):
            mlflow.set_tag("gate.status", report.status)
            mlflow.log_metric("gate_passed", 1.0 if report.passed else 0.0)
            mlflow.log_artifact(str(run_dir / "gate_report.json"))
        return True
    except Exception:  # noqa: BLE001 - logging must never fail the gate
        return False


def print_table(report: GateReport) -> None:
    print(f"\nGate profile: {report.profile}  ->  {report.status.upper()}")
    print(f"{'metric':30} {'value':>10} {'op':>4} {'threshold':>10}  ok")
    for c in report.checks:
        val = "n/a" if c["value"] is None else f"{c['value']:.4f}"
        mark = "PASS" if c["ok"] else "FAIL"
        primary = " (primary)" if c.get("primary") else ""
        print(f"{c['metric']:30} {val:>10} {c['op']:>4} {c['threshold']:>10}  {mark}{primary}")
    for r in report.regression:
        drop = "n/a" if r.get("drop") is None else f"{r['drop']:.4f}"
        mark = "PASS" if r["ok"] else "FAIL"
        print(f"{'[regression] ' + r.get('metric', r['rule']):30} {drop:>10} "
              f"{'':>4} {str(r.get('max_drop', '')):>10}  {mark}")
    if report.context:
        print("  context (not gated):")
        for c in report.context:
            val = "n/a" if c["value"] is None else f"{c['value']:.4f}"
            print(f"    {c['metric']:30} {val:>10}")
    print()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate a run against the quality gate.")
    ap.add_argument("--run-dir", default=None, help="artifacts/runs/<key>/ dir")
    ap.add_argument("--run-key", default=None,
                    help="run key (resolved under artifacts/runs/); DAG mode")
    ap.add_argument("--profile", default="release",
                    help="gate profile (default: release)")
    ap.add_argument("--gate", default=str(DEFAULT_GATE), help="path to gate.yaml")
    ap.add_argument("--production-metrics", default=None,
                    help="path to a production metrics.json for regression checks")
    ap.add_argument("--mlflow-uri", default=None)
    ap.add_argument("--no-mlflow", action="store_true")
    a = ap.parse_args(argv)

    if bool(a.run_dir) == bool(a.run_key):
        ap.error("provide exactly one of --run-dir or --run-key")
    run_dir = Path(a.run_dir) if a.run_dir else (REPO / "artifacts" / "runs" / a.run_key)
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    gate_cfg = load_gate(Path(a.gate))
    production = None
    if a.production_metrics:
        production = json.loads(Path(a.production_metrics).read_text(encoding="utf-8"))

    report = evaluate_gate(metrics, gate_cfg, a.profile, production)
    write_report(report, run_dir)
    if not a.no_mlflow:
        log_gate_to_mlflow(report, run_dir, a.mlflow_uri)
    print_table(report)
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
