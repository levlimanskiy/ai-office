# Eval sets — provenance and integrity

This directory holds the evaluation and calibration sets used by the gate and
the drift/rollback scenario. This page states **how each set was produced** and
documents the **known overlaps** between sets and between sets and the few-shot
examples, so the leakage check (`scripts/check_eval_leakage.py`) and this page
stay in sync.

## How each set was produced

| File | Records | How it was produced | Role |
|---|---|---|---|
| `eval_v1.jsonl` | 20 | **Template-generated** (deterministic, seed 42) by `scripts/gen_synthetic_docs.py`: 8 normal + 2 noisy-OCR + 10 handwritten. The 10 handwritten records are copied from `handwritten.jsonl`. | **Gate set** (frozen). Scored by `pipeline.evaluate`. |
| `dev_v1.jsonl` | 40 | **Template-generated** (seed 42) by `scripts/gen_synthetic_docs.py`; mirrors `eval_v1` ×2 plus boundary/invalid/adversarial cases. | Calibration set (tuning, few-shot source). |
| `handwritten.jsonl` | 10 | **Agent-drafted, author-approved** at the PLAN §7.1 checkpoint. Boundary / invalid / adversarial cases. | Embedded in `eval_v1` (subset). |
| `drift_v1.jsonl` | 40 | **Template-generated** (seed 11) by `scripts/make_drift_set.py`: 16 long-tail + 16 noisy-OCR + 8 new-template. Key facts pushed to the tail. | Scenario set for the T3 drift replay. |
| `eval_v2.jsonl` | 26 | **Template-generated** (seed 11) by `scripts/make_drift_set.py`: `eval_v1` (20) + 6 long/noisy cases added by the INC-001 postmortem. | Scenario set for the T5/T7 target-validation evals. |

Gold labels are **known by construction** (the generator writes the expected
values and all INN checksums are valid). `manifest.json` records the sha256 of
each file and the composition; `pipeline.dataset --verify` (CI) re-checks the
hashes against the manifest.

## Intentional overlaps (by design, not leakage)

These are expected and are reported as `INFO` by the leakage check:

- **`eval_v2 ⊇ eval_v1`** — `eval_v2` is a strict superset of `eval_v1` (the
  original 20 records plus 6 post-incident cases). All 20 `eval_v1` documents
  appear verbatim in `eval_v2`.
- **`handwritten ⊂ eval_v1`** — the 10 agent-drafted handwritten records are a
  subset of `eval_v1`.

## Known limitations (documented, not gate failures)

- **Few-shot examples were drawn from `dev_v1`.** Six `dev_v1` documents
  (`dv-001`, `dv-003`, `dv-005`, `dv-007`, `dv-009`, `dv-013`) are exact
  matches of examples in `prompts/v2/fewshot_v2.ru.txt`. This is a deliberate
  choice (few-shot examples are taken from the calibration set), but it means
  **`dev_v1` metrics are inflated** — the model has seen those exact documents
  at inference time. `dev_v1` is therefore a calibration set, not a held-out
  eval set, and its numbers should not be read as generalization performance.
- **One `eval_v1` document is a near-copy of a few-shot example.** `ev-007`
  (IT request, doc № 4413) differs from a `fewshot_v2.ru.txt` example (doc №
  4748) only in the document number (Jaccard ≈ 0.91). The model has effectively
  seen this case. This is a **real, known limitation of the gate set** and is
  reported in the `REVIEW` section of the leakage check. It is not an exact
  hash match, so it does not fail the build, but it should be read as a
  caveat on the `it_support` routing result for that one record.

There are **no exact `eval_v1`/`eval_v2` ↔ few-shot hash matches**, which is the
contamination case the gate is designed to catch.

## Leakage check

- **Script:** `scripts/check_eval_leakage.py` — normalizes each document's text
  (lowercase, strip punctuation, collapse whitespace), SHA256-hashes it, and
  reports exact overlaps across the sets and against the few-shot files. It also
  runs a Jaccard near-duplicate pass as a human-review signal (not a gate).
- **Severity model:** `FAIL` = an eval set exactly matches a few-shot example
  (exits 1); `WARN` = dev/drift/handwritten ↔ few-shot or unexpected cross-set
  overlap (exits 0); `INFO` = the intentional overlaps above (exits 0).
- **CI:** runs in `.github/workflows/ci.yml` (the "Eval leakage check" step).
- **Test:** `tests/unit/test_eval_leakage.py`.

Run it locally:

```bash
python scripts/check_eval_leakage.py
```

## Frozen status

`eval_v1.jsonl`, `dev_v1.jsonl`, `handwritten.jsonl`, `drift_v1.jsonl`,
`eval_v2.jsonl`, the gold labels, and the `gate.yaml` thresholds are **frozen**
(see `eval/CHANGELOG.md` and ADR-002). Do not edit them to change a metric;
any change requires a dated `eval/CHANGELOG.md` entry and, for thresholds, an
ADR-002 amendment.
