# Scenario evidence (PLAN.md §14.3) — file index

This directory holds the **committed** copies of the live-run evidence for the
degradation + rollback scenario. The gitignored originals
(`artifacts/monitoring/`, `artifacts/runs/`, `artifacts/airflow/`, `logs/`)
remain as local state; the files here are byte-identical copies (verified by
sha256) so the scenario is verifiable from the repo.

**End state (2026-12-18):** `v2-structured` (mv3) is production; `v3-fast`
(mv4) is previous, tagged `rolled_back` in MLflow. See `releases/current.json`
and `releases/history.jsonl`.

## monitoring/

| File | Run | Date (UTC) | Release | Result |
|---|---|---|---|---|
| `incident_v3fast.md` | H11/H12 T4 (drift slice) | 2026-12-18 11:07 | v3-fast | `overall: critical` (truncated 0.35, input_len PSI 3.80, dept_mix PSI 1.52) |
| `recovered_v2.md` | H11/H12 T6 (post-rollback drift slice) | 2026-12-18 11:19 | v2-structured | `overall: critical` (truncated 0.325; PSI signals unchanged — traffic properties) |
| `incident_v3.md` | **H9 (superseded)** | 2026-12-17 11:54 | v2-structured | `overall: critical` on the drift slice |
| `healthy_v2.md` | **H9 (superseded)** | 2026-12-17 08:58 | v2-structured | `overall: warn` on the healthy slice |
| `replay_summary.json` | **H9 (superseded)** | 2026-12-17 | — | 40/40 ok, routing_accuracy 0.975 |

> The three **H9** files are from the first (12-17) monitoring pass, when
> `v2-structured` was production. They are **superseded** by the H11/H12
> files above (12-18) and are kept for the audit trail, not as the current
> evidence.

## gate/

| File | Run | Date (UTC) | Release | Result |
|---|---|---|---|---|
| `blocked_v3fast_eval_v2_gate_report.json` | H11/H12 T7 (blocked run) | 2026-12-18 11:08 | v3-fast on `eval_v2` | **FAILED** — `critical_field_accuracy` 0.739 < 0.75 (`routing_macro_f1` passed at 1.0) |
| `blocked_v3fast_eval_v2_metrics.json` | H11/H12 T7 (blocked run) | 2026-12-18 11:08 | v3-fast on `eval_v2` | full metrics for the blocked run |
| `t5_drift_v2-structured_metrics.json` | H11/H12 T5 (target validation) | 2026-12-17 09:01 | v2-structured on `drift_v1` | `routing_macro_f1` 0.971 (config hash matches the current `v2-structured.yaml`) |
| `t5_drift_v3-fast_metrics.json` | H11/H12 T5 (target validation) | 2026-12-17 09:04 | v3-fast on `drift_v1` | `routing_macro_f1` 0.155 — **note:** this run used an earlier `v3-fast` config (pre-A2-redesign hash `1ddd3e7c…`); the current config is `94762bc0…`. The v2 side is the current config. |

> **T5 target validation:** on the long/noisy `drift_v1` traffic, v2-structured
> (`routing_macro_f1` 0.971) is far stronger than v3-fast (0.155) — the
> head-only truncation collapses routing when key facts sit in the tail. This is
> the evidence that the rollback target (v2) is the better release on drift.

## airflow/

| File | Run | Date (UTC) | Notes |
|---|---|---|---|
| `01_dependencies.txt` | H8 | 2026-12-17 10:56 | DAG structure |
| `02_success_states.txt` + `.sha256` | H8 | 2026-12-17 10:57 | success run (v2 passes gate → published) |
| `03_blocked_states.txt` + `.sha256` | H8 | 2026-12-17 10:57 | **blocked run (12-17 07:57, pre-redesign)** — `validate` fails → `publish` `upstream_failed` |
| `04_rerun_states.txt` + `.sha256` | H8 | 2026-12-17 10:57 | rerun (idempotent no-op) |

> The committed Airflow evidence is the **12-17** pass (before the v3-fast
> redesign). The **12-18** blocked run (v3-fast on `eval_v2`) is captured via
> the direct `pipeline.evaluate`/`pipeline.validate` commands in `gate/` above,
> not via an Airflow DAG run. Re-running the Airflow demos against the current
> state is handoff **H14** (see `handoff/H14-*.md`).
