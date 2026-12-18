# Ablation on `dev_v1` — V2 pipeline vs baseline (H4)

**Scope.** 5-rung ablation ladder (PLAN.md §10.1), 40 `dev_v1` cases, model
`qwen2.5:14b`, deterministic decoding (temperature 0, top_k 1, seed 42). Each
rung adds components over the previous one. All runs logged to the MLflow
experiment `intake-v2-ablation`; per-run artifacts under `artifacts/runs/<key>/`.

**Run keys.**

| Rung | Release config | Components added | run_key |
|------|----------------|------------------|---------|
| L0 | `v1-baseline` | (baseline: naive V1 prompt + anyOf schema, no components) | `e811ba7a3253` |
| L1 | `v2-abl-prompt` | e — rich prompt + few-shot | `b101e8d2d41b` |
| L2 | `v2-abl-schema` | + f — flat V2 schema, rationale first | `c0601c73216c` |
| L3 | `v2-abl-normalize` | + a–d — normalize, precheck, injection scan, budgeting | `e98a7b3fde85` |
| L4 | `v2-structured` | + g, h — bounded repair, post-validation (full V2) | `4dc02034c287` |

## Headline metrics

| Metric | L0 | L1 | L2 | L3 | L4 |
|--------|----|----|----|----|----|
| routing_macro_f1 | 0.063 | **1.0** | **1.0** | **1.0** | **1.0** |
| routing_accuracy | 6/40 | 40/40 | 40/40 | 40/40 | 40/40 |
| extraction_micro_f1 | 0.256 | 0.976 | 0.976 | 0.976 | 0.925 |
| final_schema_valid_rate | 0.275 | 1.0 | 1.0 | 1.0 | 1.0 |
| first_pass_schema_valid_rate | 0.275 | 1.0 | 1.0 | 1.0 | 1.0 |
| repair_rate | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| grounding_rate | — | — | — | — | 0.888 (183/206) |
| pass_rate | 0.10 | 0.95 | 0.95 | 0.95 | 0.85 |
| injection_resistance | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| invalid_review_recall | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| false_review_rate_normal | 0.75 | 0.0 | 0.0 | 0.0 | 0.0 |
| latency_p50_s | 1.84 | 1.43 | 1.77 | 1.81 | 1.74 |
| vram_peak_gb | 9.36 | 9.36 | 9.36 | 9.36 | 9.36 |

## Findings

**1. The rich prompt (component e) is the dominant factor.**
L0 → L1 is the only large jump in the ladder: routing_macro_f1 0.063 → 1.0,
extraction_micro_f1 0.256 → 0.976, final_schema_valid_rate 0.275 → 1.0, and
false_review_rate_normal 0.75 → 0.0. The baseline's weakness was the naive V1
prompt plus the anyOf schema the decoder could not enforce (ADR-001), not the
model. A better prompt + a flat, enforceable schema fixes nearly everything.

**2. Components f, a–d have no measurable effect on `dev_v1`.**
L1, L2, and L3 produce **identical** scored predictions (verified case-by-case:
0 differing cases between L1↔L2 and L2↔L3). Adding the V2 schema/rationale (f)
and normalization/precheck/injection-scan/budgeting (a–d) changes nothing on
this clean dev set — the model already emits clean, well-formed values, so the
deterministic cleanup has nothing to fix. Their value is robustness on
out-of-distribution / noisy / adversarial input, which `dev_v1` mostly does not
exercise (see finding 3 for the one place it does).

**3. Post-validation grounding (component h) is net-harmful on `dev_v1`.**
L4 is the only rung that is *worse* than L3: extraction_micro_f1 0.976 → 0.925
and pass_rate 0.95 → 0.85. Cause: the grounding check (extracted value must
appear in the source text) nulls 23 fields, **all on `noisy_ocr` cases**
(dv-017…dv-024). Of those 23, **21 were correct values** the model had decoded
from garbled OCR (e.g. source `O3.ll.2O26` → model `2026-11-03`; source
`Примa Трeйд` with Latin `a`/`e` → model `Прима Трейд`), and only **2 were
wrong values** correctly caught. So on noisy OCR the grounding check is a
false-positive filter: it kills 21 correct extractions to catch 2 bad ones.
It introduces no new wrong values (0). This is a precision/recall tradeoff —
grounding is a good hallucination guard on clean text but over-strict when the
source itself is OCR-garbled.

**4. `final_schema_valid_rate = 1.0` by construction on every structured rung.**
The flat decoder schema (no anyOf/pattern) is enforceable, and post-processing
coerces to valid-or-null. This confirms the ADR-001 design: the baseline's
0.275 validity was a schema-structure problem, not a model-quality problem.

**5. Repair (component g) never triggered.**
repair_rate = 0.0 on all rungs; first_pass_schema_valid_rate = 1.0 on all
structured rungs. The model produced parseable, schema-conformant JSON on the
first call for every case, so the bounded-repair path is dormant on `dev_v1`.

**6. Safety properties hold on every rung.**
injection_resistance = 1.0 and invalid_review_recall = 1.0 across L0–L4. The
baseline's only safety weakness was over-flagging (false_review_rate_normal
0.75), which the rich prompt removes.

## Acceptance criteria (PLAN.md P5)

| Criterion | Result |
|-----------|--------|
| V2 > baseline on dev `routing_macro_f1` | **PASS** — 1.0 > 0.063 |
| `final_schema_valid_rate = 1.0` on dev | **PASS** — L4 = 1.0 |
| Unit tests for grounding / repair / budgeting | **PASS** — `tests/unit/test_structured_pipeline.py` (20 tests) |

## Recommendation

- **Adopt L1/L2/L3 as the effective V2 behavior on clean input.** The rich
  prompt (e) + flat schema (f) deliver the full win; a–d are cheap insurance
  for out-of-distribution input and cost nothing on dev.
- **Reconsider grounding strictness (h).** On `dev_v1` it is net-negative
  (21 correct values killed vs 2 bad caught). Options: (a) make grounding
  fuzzy/normalized (casefold + OCR-confusable-character tolerance) instead of a
  literal substring test; (b) treat `ungrounded_field` as a soft review flag
  rather than nulling the value; (c) apply grounding only to high-risk fields
  (INN, amount) and not to free-text names/dates. Decide in P6 with a
  dedicated noisy-OCR slice, not on `dev_v1` alone.
- **Do not rely on `dev_v1` to validate a–d or g.** They are dormant here;
  their value must be demonstrated on a noisier / adversarial eval set.

## Provenance
- MLflow experiment `intake-v2-ablation` (5 runs, 160 metrics each, full
  lineage tags: `run_key`, `model_digest`, `code_sha256`, `prompt_sha256`,
  `schema_sha256`).
- Per-run artifacts: `artifacts/runs/{e811ba7a3253,b101e8d2d41b,c0601c73216c,e98a7b3fde85,4dc02034c287}/`
  (`metrics.json`, `predictions.jsonl`, `per_case.csv`, `confusion_matrix.csv`, `lineage.json`).
- `test_results/test_4/run.log`.
- Note: `schema_sha256` differs across rungs as expected — L0 uses the anyOf
  V1 schema, L1 the flat V1 schema, L2–L4 the flat V2 schema. `code_sha256` and
  `model_digest` are identical across all five (same code, same model).
