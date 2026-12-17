# Cost and resources (PLAN.md §14.5)

> **Generated file — do not edit by hand.** Produced by
> `scripts/generate_resources.py` (run `make facts`) from the committed
> reference run `v2@eval_v1` (`artifacts/reference/v2@eval_v1/`). Regenerate after a
> new reference lands so this doc never drifts from the artifacts it describes.

## Environment

- Model: **qwen2.5:14b** (Ollama 0.40.19)
- Compute: **CPU (gpu=null)**
- Python 3.12.16; sampling seed 42 (temperature 0, top_k 1 — deterministic)
- Reference set: `v2@eval_v1` (20 documents)

## Per-document cost

| Metric | Value |
|---|---|
| Mean input tokens | 2345 |
| Mean output tokens | 103 |
| Latency p50 (median) | 1.64 s |
| Latency p95 | 2.20 s |
| VRAM peak | not measured (CPU run — `lineage.gpu` is null) |
| CPU-seconds per document | n/a (CPU run — reported as CPU-seconds, not GPU-seconds) |

## Throughput and queue policy

- **Throughput at `NUM_PARALLEL=1`:** ≈ 2191.2 documents/hour
  (= 3600 s / median latency 1.64 s). The service is single-flight
  (`asyncio.Semaphore(1)` around the LLM call for VRAM exclusivity), so
  throughput scales only by adding replicas, not by raising concurrency.
- **Queue policy:** a request that cannot acquire the LLM slot within
  `LLM_MAX_QUEUE_WAIT_S` = 20 s gets `503 busy` with
  `Retry-After: 1` (clients back off and retry).
- **Input limit:** `MAX_INPUT_CHARS` = 30,000 chars (larger bodies
  are rejected before the LLM call).

## Capacity example

- **1 000 documents/day** ≈ 27.4 CPU-minutes of model time
  (1 000 × 1.64 s median latency).
- **Order-of-magnitude energy:** 1 000 docs/day ≈ 0.16 kWh/day at ~0.35 kW board power (a bound, not a metered figure).

## Cost

- **Subscription cost: zero.** Local inference on owned hardware; there is no
  per-token API bill. The only recurring cost is electricity, bounded above.
- No false monetary precision is claimed: the energy figure is an
  order-of-magnitude bound from board power, not a metered reading.

## Data honesty

- This reference run is **CPU (gpu=null)**. VRAM peak and GPU-seconds are therefore **not measured** and are reported as such rather than invented.
- Throughput uses the **median (p50)** latency as the representative
  per-document latency; the p95 is reported separately for the tail.

