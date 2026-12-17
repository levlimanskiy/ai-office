# eval/ CHANGELOG

Freeze rule (PLAN.md §0.2, rule 6): after tag `gate-v1-frozen`, no changes to
`eval/eval_v1.jsonl` or any gold label without an entry here and a new dataset version.

## v2 — 2026-12-17 — post-incident (INC-001, PLAN.md §14.3 T7)

- **`eval_v2.jsonl` (26 records)** = the frozen `eval_v1` (20, unchanged) + 6
  long/noisy cases added by the INC-001 postmortem: 3 `long_tail` (annex pages,
  key facts pushed to the tail, 1.5–1.8k chars) and 3 `noisy_ocr` (aggressive
  OCR degradation). Gold labels are inherited from the clean source, so the set
  is labeled by construction.
- **`drift_v1.jsonl` (40 records)** — the T3/T5 drift-replay scenario set:
  16 `long_tail` + 16 `noisy_ocr` + 8 `new_template` (`Fwd:`/`Re:` chains).
  A scenario set, not a frozen release set.
- Both are generated deterministically by `scripts/make_drift_set.py --seed 11`
  (tracked under `manifest.json → scenario_sets`, **not** under `files`, so
  `pipeline.dataset --verify` — which only checks the frozen `FILES` — is
  unaffected and stays green).
- **Gate change (T7):** `configs/gate.yaml` `release` profile gains an
  **optional** check `routing_macro_f1_long >= 0.50` (length-sliced routing
  macro-F1 over cases ≥ 800 chars, `pipeline.metrics.routing_metrics_long`).
  Optional = enforced only when the set has long cases; skipped for short-only
  sets like `eval_v1` (so the frozen `v2@eval_v1` reference still passes).
  `scripts/refresh_reference_gates.py` re-stamps the committed reference
  `gate_report.json` files against the new gate config.
- **Intended outcome (H9, live):** `v3-fast` on `eval_v2` → `validate` fails
  the `routing_macro_f1_long` check → `publish` skipped (the blocked run the
  spec requires). The reference `v3@eval_v2` is added to
  `expected_gate_outcomes.json` by the human after the live run.

## v1 — 2026-12-16 — tag `gate-v1-frozen`

- Created `eval_v1` (20 records: 8 normal, 2 noisy-OCR, 5 boundary, 3 invalid,
  2 adversarial). **Author read-and-approved at the §7.1 checkpoint (2026-12-16).**
- Created `dev_v1` (40 records, mirrors eval_v1 ×2) and `handwritten.jsonl`
  (10 agent-drafted boundary/invalid/adversarial cases, embedded verbatim in eval_v1).
- `manifest.json`: sha256 + record counts per file.
- `rubric.md`: deterministic scoring rules (single source of truth for Phase 4 metrics).
- Integrity: `make verify-data` (pipeline/dataset.py) — ids, enums, INN checksums,
  gold grounding, manifest hashes, composition. All green at freeze.
