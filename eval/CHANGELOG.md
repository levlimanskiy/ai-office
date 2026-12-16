# eval/ CHANGELOG

Freeze rule (PLAN.md §0.2, rule 6): after tag `gate-v1-frozen`, no changes to
`eval/eval_v1.jsonl` or any gold label without an entry here and a new dataset version.

## v1 — 2026-12-16 — tag `gate-v1-frozen`

- Created `eval_v1` (20 records: 8 normal, 2 noisy-OCR, 5 boundary, 3 invalid,
  2 adversarial). **Author read-and-approved at the §7.1 checkpoint (2026-12-16).**
- Created `dev_v1` (40 records, mirrors eval_v1 ×2) and `handwritten.jsonl`
  (10 agent-drafted boundary/invalid/adversarial cases, embedded verbatim in eval_v1).
- `manifest.json`: sha256 + record counts per file.
- `rubric.md`: deterministic scoring rules (single source of truth for Phase 4 metrics).
- Integrity: `make verify-data` (pipeline/dataset.py) — ids, enums, INN checksums,
  gold grounding, manifest hashes, composition. All green at freeze.
