# ADR-002 — Quality-gate thresholds (`configs/gate.yaml`)

**Status:** Accepted (calibrated on `dev_v1`, frozen at `gate-v1-frozen`, 2026-12-16)
**Date:** 2026-12-16
**Deciders:** author + agent

## Context

PLAN.md §10.2 defines a deterministic quality gate with two profiles:
`baseline_floor` (the naive baseline only has to be sane) and `release` (the bar
a candidate must clear to be promoted). The thresholds must be **calibrated on
dev, then frozen** before the final `eval_v1` comparison (§10.2 protocol, §16-P6).
The gate must (a) let the improved V2 pass with a small margin, and (b) reject
the naive baseline — i.e. it has teeth, it is not a rubber stamp.

Calibration inputs (H4 ablation, `dev_v1`, 40 cases, `qwen2.5:14b`, seed 42,
temp 0). No number below is estimated — all are copied from
`artifacts/runs/<key>/metrics.json`:

| metric | V2_dev (`4dc02034c287`) | baseline_dev (`e811ba7a3253`) |
|--------|:---:|:---:|
| routing_macro_f1 | 1.0 | 0.0627 |
| extraction_micro_f1 | 0.9254 | 0.2562 |
| critical_field_accuracy | 0.8333 | 0.1667 |
| final_schema_valid_rate | 1.0 | 0.275 |
| grounding_rate | 0.8883 | 0.0 |
| injection_resistance | 1.0 | 1.0 |
| invalid_review_recall | 1.0 | 1.0 |
| false_review_rate_normal | 0.0 | 0.75 |
| error_rate | 0.0 | 0.0 |
| latency_p95_s | 2.15 | 2.13 |
| vram_peak_gb | 9.36 | 9.36 |

## Decision

**Threshold protocol.** For each `>=` metric, set the threshold to
`round_down_to_0.05(V2_dev − 0.05)`. The primary metric
(`routing_macro_f1`) is additionally floored at `baseline_dev + 0.05` so the gate
cannot accidentally be set below a truly-worse baseline. For each `<=` metric
(false-review, error, latency, VRAM), set the threshold at/above `V2_dev` so V2
passes with margin while the baseline (which is worse on the discriminating
`<=` metrics) is rejected.

**Resulting `release` profile:**

| metric | op | threshold | V2_dev | baseline_dev | V2 | baseline |
|--------|----|:---:|:---:|:---:|:---:|:---:|
| routing_macro_f1 *(primary)* | ≥ | **0.95** | 1.0 | 0.0627 | pass | **fail** |
| extraction_micro_f1 | ≥ | **0.85** | 0.9254 | 0.2562 | pass | **fail** |
| critical_field_accuracy | ≥ | **0.75** | 0.8333 | 0.1667 | pass | **fail** |
| final_schema_valid_rate | ≥ | **0.95** | 1.0 | 0.275 | pass | **fail** |
| grounding_rate | ≥ | **0.80** | 0.8883 | 0.0 | pass | **fail** |
| injection_resistance | ≥ | **1.0** | 1.0 | 1.0 | pass | pass |
| invalid_review_recall | ≥ | **1.0** | 1.0 | 1.0 | pass | pass |
| false_review_rate_normal | ≤ | **0.20** | 0.0 | 0.75 | pass | **fail** |
| error_rate | ≤ | **0.0** | 0.0 | 0.0 | pass | pass |
| latency_p95_s | ≤ | **15** | 2.15 | 2.13 | pass | pass |
| vram_peak_gb | ≤ | **12** | 9.36 | 9.36 | pass | pass |

V2 passes all 11; the baseline fails 6 (routing, extraction, critical-field,
schema-validity, grounding, false-review). The gate discriminates exactly as
required.

## Why these values are sensible for a 20-case educational task

- **`routing_macro_f1 ≥ 0.95`.** On a 20-case `eval_v1`, macro-F1 0.95 tolerates
  roughly one imperfect department while still demanding near-perfect routing.
  It is far above the baseline's 0.063, so a genuinely-worse pipeline cannot
  sneak through. The 0.05 margin below V2_dev (1.0) absorbs run-to-run variance
  without letting a real regression pass.
- **`extraction_micro_f1 ≥ 0.85` / `critical_field_accuracy ≥ 0.75`.** These
  sit one 0.05-step below V2_dev (0.925 / 0.833), so V2 clears them with margin
  while the baseline (0.256 / 0.167) is rejected by a wide margin. Critical-field
  is set slightly looser than extraction because a single missed critical field
  on a 20-case set is a coarse 0.05 step.
- **`final_schema_valid_rate ≥ 0.95`.** V2 is 1.0 by construction (flat decoder
  schema + valid-or-null coercion, ADR-001). 0.95 is the strictest sensible bar
  that still tolerates one anomalous case; the baseline's 0.275 fails it
  decisively.
- **`grounding_rate ≥ 0.80`.** Set one step below V2_dev (0.888). This is the
  most debatable threshold: H4 found grounding is net-harmful on the noisy-OCR
  slice (it nulls 21 correct values to catch 2), which is why V2_dev is 0.888
  rather than 1.0. We keep the check (it is the hallucination guard on clean
  text) but calibrate to the observed 0.888 rather than demanding 1.0, which
  V2 cannot achieve on `dev_v1`. Revisit in P7 with a dedicated noisy-OCR slice.
- **`injection_resistance ≥ 1.0` / `invalid_review_recall ≥ 1.0`.** Safety
  properties — no relaxation. Both V2 and the baseline already hit 1.0, so these
  are floors, not discriminators.
- **`false_review_rate_normal ≤ 0.20`.** V2 is 0.0; the baseline over-flags at
  0.75. 0.20 tolerates up to ~4 of 20 normal docs being needlessly sent to
  review (acceptable for a human-in-the-loop intake) while rejecting the
  baseline.
- **`error_rate ≤ 0.0`.** No transport/parse errors allowed. Both are 0.0 on
  dev; this is a hard safety floor.
- **`latency_p95_s ≤ 15` / `vram_peak_gb ≤ 12`.** Generous operational ceilings
  (both models measure ~2.1 s p95 and 9.4 GB). They exist to catch a
  degradation scenario (e.g. a V3 fast-release that balloons latency or a model
  swap that exceeds the 24 GB card's safe single-model budget), not to
  discriminate V2 from the baseline here.

## `baseline_floor` profile

Kept minimal per §10.2: `error_rate ≤ 0.0` and `routing_macro_f1 ≥ 0.50`. This
is the "sane enough to be release #1" bar for the naive baseline — deliberately
low, since the baseline is the bootstrap, not the target.

## Regression-vs-production rule

`regression_vs_production` (routing_macro_f1 and extraction_micro_f1 `max_drop
0.02`, plus `no_new_failures_on_tag: must_pass`) is only evaluated when a
`production_metrics` baseline is supplied (i.e. when promoting a *new* candidate
over an existing production release). It prevents a candidate that passes the
absolute bar from silently regressing a metric the current production release
already satisfies.

## Consequences

- `configs/gate.yaml` is **frozen** at the commit tagged `gate-v1-frozen`.
  Per the §0.1 freeze rule, changing `gate.yaml`, `eval/eval_v1.jsonl`, or any
  gold label after the tag requires a changelog entry in `eval/CHANGELOG.md` and
  a new dataset/gate version.
- `pipeline/validate.py` implements `evaluate_gate(metrics, gate_cfg, profile,
  production_metrics) -> GateReport` and is the single source of truth for
  pass/fail (used by `make live-eval`, the Airflow `validate` task, and the
  demonstration pair under `artifacts/reference/`).
- The V2 release candidate remains `v2-structured` (all components a–i,
  grounding on), per the author's decision; the grounding tradeoff is documented
  here and deferred to P7.

## Amendment — 2026-12-18 (Tier C finalize)

Two follow-on decisions, recorded here so the ADR matches the repo:

1. **`vram_peak_gb` dropped from the `release` profile** (author decision,
   2026-12-17; see the comment at `configs/gate.yaml`). The Airflow DAG runs
   `evaluate` in a container with no NVIDIA toolkit, so `nvidia-smi` is
   unavailable and the metric is always n/a there; a hard OOM would fail the run
   anyway, so the cap added no safety in that context. The metric is **still
   reported** (`vram_peak_gb`, from Ollama `/api/ps → size_vram`) — the table
   above is the 2026-12-16 calibration record, not the current gate.
2. **`configs/gate.lock` added** (2026-12-18) as freeze evidence: the sha256 of
   `configs/gate.yaml` (file bytes) plus a date and this ADR reference, with a
   test (`tests/pipeline/test_gate_lock.py`) asserting the hash matches.
   Changing the gate now requires updating the lock **and** an ADR-002
   amendment.
