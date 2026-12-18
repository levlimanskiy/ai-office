# Cost and resources (PLAN.md §14.5)

> **Generated file — do not edit by hand.** Produced by
> `scripts/generate_resources.py` (run `make facts`) from the committed
> reference run `v2@eval_v1` (`artifacts/reference/v2@eval_v1/`). Regenerate after a
> new reference lands so this doc never drifts from the artifacts it describes.

## Environment

- Model: **qwen2.5:14b** (Ollama 0.40.19)
- Compute: **NVIDIA GeForce RTX 3090 (24576 MiB)**
- Python 3.12.16; sampling seed 42 (temperature 0, top_k 1 — deterministic)
- Reference set: `v2@eval_v1` (20 documents)

## Per-document cost

| Metric | Value |
|---|---|
| Mean input tokens | 2345 |
| Mean output tokens | 103 |
| Latency p50 (median) | 1.71 s |
| Latency p95 | 2.43 s |
| VRAM peak | 9.36 GB |
| GPU-seconds per document | 1.71 s/document |

## Throughput and queue policy

- **Throughput at `NUM_PARALLEL=1`:** ≈ 2103.3 documents/hour
  (= 3600 s / median latency 1.71 s). The service is single-flight
  (`asyncio.Semaphore(1)` around the LLM call for VRAM exclusivity), so
  throughput scales only by adding replicas, not by raising concurrency.
- **Queue policy:** a request that cannot acquire the LLM slot within
  `LLM_MAX_QUEUE_WAIT_S` = 20 s gets `503 busy` with
  `Retry-After: 1` (clients back off and retry).
- **Input limit:** `MAX_INPUT_CHARS` = 30,000 chars (larger bodies
  are rejected before the LLM call).

## Capacity example

- **1 000 documents/day** ≈ 28.5 GPU-minutes of model time
  (1 000 × 1.71 s median latency).
- **Order-of-magnitude energy:** 1 000 docs/day ≈ 0.17 kWh/day at ~0.35 kW board power (a bound, not a metered figure).

## Cost

- **Subscription cost: zero.** Local inference on owned hardware; there is no
  per-token API bill. The only recurring cost is electricity, bounded above.
- No false monetary precision is claimed: the energy figure is an
  order-of-magnitude bound from board power, not a metered reading.

## Data honesty

- This reference run is **NVIDIA GeForce RTX 3090 (24576 MiB)**. VRAM and GPU-seconds are reported from the run.
- Throughput uses the **median (p50)** latency as the representative
  per-document latency; the p95 is reported separately for the tail.

