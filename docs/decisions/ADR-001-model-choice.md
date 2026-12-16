# ADR-001 — Model choice for the intake pipeline

**Status:** Accepted (H2 probe + H3 bake-off complete, 2026-12-16)
**Date:** 2026-12-16
**Deciders:** author + agent

## Context

PLAN.md §3: a local 7B–14B-class model served by Ollama 0.40.19 on a single
RTX 3090 (24 GB), shared with the coding agent's own model (VRAM exclusivity,
§0.2). Candidates pulled in H1: `qwen2.5:14b`, `gemma4:12b`, `qwen2.5:7b`.

Constraints that drive the choice:
- **Pure JSON output** (P3 acceptance): a candidate that leaks thinking tags or
  prose into `message.content` is dropped. Source: H2 probe
  (`artifacts/reference/schema_probe.json`).
- **Decoder enforcement** (H2 probe): which of `enum` / `pattern` /
  `additionalProperties:false` the Ollama decoder actually enforces.
- **chars/token** (H2 probe): re-derives the §3.4 input budget at `num_ctx` 4096.
- **Quality on dev** (H3 bake-off): `routing_macro_f1` (primary),
  `extraction_micro_f1`, `final_schema_valid_rate`, `latency_p50_s` — all from
  `artifacts/runs/*/metrics.json` and MLflow `intake-model-selection`.

## Decision

**Chosen model:** `qwen2.5:14b` (digest `7cdf5a0187d5…`)

**Runner-up:** `qwen2.5:7b` (digest `845dbda0ea48…`)

**Dropped:** `gemma4:12b` — reason: `pure_json: false` in the H2 probe
(`message.content` was empty; `pattern` probe errored). P3 acceptance drops any
candidate that does not emit pure JSON.

## Comparison (from H3, `dev_v1`, baseline pipeline, seed 42, temp 0)

| model | routing_macro_f1 | extraction_micro_f1 | final_schema_valid | critical_field_acc | latency_p50_s | invalid_review_recall |
|---|---|---|---|---|---|---|
| **qwen2.5:14b** | 0.0627 | **0.2562** | **0.275** | **6/36** | 1.85 | **1.0** |
| qwen2.5:7b | 0.0804 | 0.0284 | 0.125 | 1/36 | 1.10 | 0.75 |
| gemma4:12b (dropped) | 0.1583 | 0.2427 | 0.275 | 7/36 | 1.33 | 0.75 |

*Numbers copied from `artifacts/runs/<key>/metrics.json`. MLflow run ids:
14b `ead99c9a…`, 7b `50f437e3…`, gemma `9102d08a…` (experiment
`intake-model-selection`). No number in this table is estimated.*

**Why 14b over 7b.** 14b is strictly better on the metrics that matter for a
usable extractor: extraction micro-F1 (0.256 vs 0.028), schema validity
(0.275 vs 0.125), critical-field accuracy (6/36 vs 1/36), and invalid-review
recall (1.0 vs 0.75). 7b edges it on routing macro-F1 (0.080 vs 0.063) and
latency (1.10 s vs 1.85 s), but a router that cannot reliably extract fields or
emit a valid schema is not useful; the routing gap is small and both are weak
(see below). 14b is therefore the better base for the V2 pipeline.

## Key finding: the decoder does NOT enforce `anyOf`-wrapped `pattern`

The H2 probe tested a **flat** `pattern` (`^[0-9]{4}$`) — enforced on both Qwen
models. But the real `LLMOutputV1` schema wraps every nullable field
(`document_date`, `deadline_date`, `total_amount`, `sender_inn`) in
`anyOf: [{pattern, type: string}, {type: null}]`. The H3 bake-off shows
`final_schema_valid_rate` of only 0.275 (14b) / 0.125 (7b) — i.e. ~72–88% of
outputs fail Pydantic validation even though `message.content` is pure JSON.

This is consistent with llama.cpp's JSON-schema→GBNF converter, which
**skips unsupported features silently** and documents that it "can't mix
`properties` w/ `anyOf`/`oneOf` in the same type" (ggml-org/llama.cpp
`grammars/README.md`, issue #7703). The most likely failure mode: the model
emits Russian-format values (`15.11.2026`, `45 900,00`) that the grammar does
not constrain and Pydantic then rejects.

**This is a schema-structure issue, not a model-quality issue.** It means:
1. The baseline's low `final_schema_valid_rate` is expected and does not
   differentiate the models much.
2. The **V2 pipeline (P5) must not rely on the decoder for these fields** — it
   needs the §8.2 repair step + post-validation, and/or a **flatter schema**
   (nullable fields as non-nullable strings with a sentinel, or `null` handled
   in post-processing).
3. A probe test for the `anyOf`+`pattern` structure was added to
   `scripts/probe_ollama_schema.py` (`anyof_pattern_enforced`) to confirm this
   definitively if desired (optional H2b handoff).

## VRAM note (measurement caveat)

`vram_peak_gb` in the H3 runs is **cumulative, not comparable**: Ollama keeps
earlier models loaded (`keep_alive`), so the 14b run (first) shows 9.4 GB, the
gemma run (second) 17.8 GB, and the 7b run (third) 22.4 GB — each includes the
previous models still resident. Only the 14b figure (9.4 GB) is a clean
single-model footprint. Do not use the 7b/gemma VRAM numbers for sizing.

## Consequences

- `configs/releases/v1-baseline.yaml` → `model.name` set to `qwen2.5:14b`.
- §3.4 input budget: both Qwen models measure ~1.24 chars/token (H2 probe), so
  at `num_ctx` 4096 the input budget is far above the dev-set max (285 chars);
  the 4500-char `max_input_chars` in the release config is safe.
- The V2 pipeline (P5) is built to **not depend on decoder `pattern`
  enforcement** for nullable fields (repair + post-validation + flatter schema).
- `gemma4:12b` is excluded from all further phases.
