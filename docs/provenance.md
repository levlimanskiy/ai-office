# Provenance — release lineage and committed reference evidence

Every number in this report is copied from committed artifacts
(`releases/`, `artifacts/reference/`, `artifacts/runs/`, `configs/gate.yaml`)
or from git history. Nothing here is estimated.

## Release lineage (`releases/history.jsonl`)

Six events, in order:

| # | event | release_id | model_version | run_key | at (UTC) | gate |
|---|-------|-----------|:---:|---------|----------|------|
| 1 | bootstrap | `v1-baseline` | 1 | `59ee757cb7a2` | 2026-12-16 13:00:00 | bootstrap (bypass) |
| 2 | publish | `v2-structured` | 2 | `f26b0e908e0e` | 2026-12-16 13:00:05 | passed |
| 3 | publish | `v2-structured` | 3 | `59c092a4f9d3` | 2026-12-17 07:44:51 | passed |
| 4 | publish | `v3-fast` | 4 | `d417b33f2d1a` | 2026-12-18 09:14:06 | passed |
| 5 | rollback | `v2-structured` | 3 | `59c092a4f9d3` | 2026-12-18 11:13:25 | (rollback to event 3) |
| 6 | publish | `v2-structured` | 5 | `1c1e8acaf3a3` | 2026-12-18 12:40:18 | passed |

`releases/current.json` points at event 6 — a re-publish of `v2-structured`
(model_version 5, run `1c1e8acaf3a3`) — with `previous` = event 3
(`v2-structured`, model_version 3, run `59c092a4f9d3`). Event 6 is the H14
success demo (Airflow Demo 2), which re-published `v2-structured` on `eval_v1`
and created a new MLflow model version (mv5). `v3-fast` (mv4) is tagged
`rolled_back` in MLflow.

## Why there are two `v2-structured` publishes (mv2 vs mv3)

This is **not** a duplicate. The same `release_id` was published twice because
three things changed between the two publishes, so the second publish is a
genuinely different artifact (a new MLflow model version):

| | **mv2** (`f26b0e908e0e`) | **mv3** (`59c092a4f9d3`, previous) |
|---|---|---|
| published (UTC) | 2026-12-16 13:00:05 | 2026-12-17 07:44:51 |
| host | `NewHorizons` (bare metal, RTX 3090) | `9787a408e5a6` (container) |
| `code_sha256` | `e638bc26d034…` | `f0f7618f013e…` |
| gate (raw file sha256) | `1a7a59c1fc1d…` = commit `5078a5a` (**vram IN**) | `f4de86b9f0b7…` = commit `3a9bc7b` (**vram dropped**) |
| gate verdict | passed | passed |
| `vram_peak_gb` (metrics) | **9.363** (measured) | n/a (no NVIDIA toolkit in container) |

So mv3 is a re-publish of the same logical release after (a) the code changed,
(b) the gate changed (the `vram_peak_gb` check was dropped — see below), and
(c) the run environment moved from bare metal to a container. The model version
incremented 2 → 3 for that reason.

## `configs/gate.yaml` version history

The gate file changed three times. Raw-file sha256 (what `lineage.json` records)
and canonical sha256 (what `gate_report.json` records, i.e. the parsed config)
are different hash functions of the same content:

| commit | change | raw sha256 | canonical sha256 | `vram_peak_gb` |
|--------|--------|-----------|------------------|:---:|
| `5078a5a` (P6) | initial frozen gate | `1a7a59c1fc1d…` | `c23fc860a8ae…` | **present** |
| `3a9bc7b` | drop `vram_peak_gb` (author decision) | `f4de86b9f0b7…` | `1d8be6a63aa3…` | dropped |
| `d64b8a6` (P12) | add optional `routing_macro_f1_long` | `19e61ebab42f…` | `0b0be0f57f56…` | dropped |

The **current** `configs/gate.yaml` is commit `d64b8a6` (canonical
`0b0be0f57f56…`). The `vram_peak_gb` drop is documented in `gate.yaml` L41–45
and in ADR-002: the Airflow DAG runs `evaluate` in a container with no NVIDIA
toolkit, so `nvidia-smi` is unavailable and the metric is always n/a there.

## The committed reference evidence (`artifacts/reference/`)

`artifacts/reference/v2@eval_v1/` is the CI stand-in for the live gate
(`tests/pipeline/test_reference_gate.py`). It is **not** a copy of mv3. It is
the **bare-metal mv2 run** (`f26b0e908e0e`), chosen deliberately:

- mv2 is the only `v2-structured` run that has a **real** `vram_peak_gb`
  (9.363 GB, measured on the RTX 3090). The container runs (mv3 and the
  earlier `7265c38bb38b`) have `vram_peak_gb = null` because there is no
  NVIDIA toolkit in the container.
- mv2 **passed the original vram-IN gate** (`c23fc860a8ae…`). It is therefore
  the strongest, least-ambiguous piece of evidence that `v2-structured` clears
  the bar.
- The committed `gate_report.json` is re-stamped against the **current** gate
  (`0b0be0f57f56…`) by `scripts/refresh_reference_gates.py`. Re-stamping only
  re-runs `evaluate_gate` on the committed `metrics.json`; it does not touch
  `metrics.json` or `lineage.json`, and it does not change the verdict
  (mv2 passes both the original and the current gate). This is a re-validation
  against a legitimately-changed gate, not a fail→pass flip: mv2's underlying
  run already passed the stricter original gate.

`artifacts/reference/v1@eval_v1/` is the bootstrap run `59ee757cb7a2` and is
expected to **fail** the release gate (see the note in
`expected_gate_outcomes.json`): it became release #1 only via
`publish --bootstrap`, which bypasses the gate.

## How to verify

```bash
# Reference evidence is fresh and matches the expected outcome.
.venv/bin/python -m pytest tests/pipeline/test_reference_gate.py -v

# Re-stamp the reference gate reports against the current gate (no inference).
.venv/bin/python scripts/refresh_reference_gates.py

# Confirm the gate-file version history.
git log --oneline -- configs/gate.yaml
for c in 5078a5a 3a9bc7b d64b8a6; do
  printf '%s  ' "$c"; git show "$c:configs/gate.yaml" | sha256sum | cut -c1-16
done
```
