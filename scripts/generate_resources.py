#!/usr/bin/env python3
"""generate_resources.py — write docs/resources.md from eval artifacts (PLAN.md §14.5).

The §14.5 cost & resources doc is *generated*, not typed by hand: it reads the
committed reference run's ``metrics.json`` + ``lineage.json`` and derives the
per-document cost, throughput, queue policy, a capacity example, and an
order-of-magnitude energy figure. Re-run with ``make facts`` after a new
reference lands so the doc never drifts from the artifacts it describes.

Data honesty: the reference run may be CPU (``lineage.gpu == null``). In that
case VRAM peak and "GPU-seconds" are reported as *not measured (CPU run)*
rather than invented. Throughput uses the median (p50) latency as the
representative per-document latency and says so. No false monetary precision —
subscription cost is zero and the energy figure is an order-of-magnitude bound.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REF_DIR = REPO / "artifacts" / "reference"
OUT = REPO / "docs" / "resources.md"

# Service config defaults (app/service/config.py) — quoted, not imported, so the
# generator stays dependency-free and matches the committed config.
LLM_MAX_QUEUE_WAIT_S = 20.0
MAX_INPUT_CHARS = 30000
BOARD_POWER_KW = 0.35  # ~0.35 kW board power, order-of-magnitude energy bound


def _num(x: object) -> float | None:
    return float(x) if isinstance(x, (int, float)) and x is not None else None


def _fmt(x: float | None, nd: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def load(ref: str) -> tuple[dict, dict]:
    d = REF_DIR / ref
    metrics = json.loads((d / "metrics.json").read_text(encoding="utf-8"))
    lineage = json.loads((d / "lineage.json").read_text(encoding="utf-8"))
    return metrics, lineage


def build(ref: str, metrics: dict, lineage: dict) -> str:
    gpu = lineage.get("gpu")
    is_gpu = gpu is not None
    if is_gpu and isinstance(gpu, dict):
        # lineage.gpu is {"name", "driver_version", "memory_total"} (lineage.py)
        gpu_label = f"{gpu.get('name', 'GPU')} ({gpu.get('memory_total', '?')})"
    elif is_gpu:
        gpu_label = str(gpu)
    else:
        gpu_label = "CPU (gpu=null)"

    lat_p50 = _num(metrics.get("latency_p50_s"))
    lat_p95 = _num(metrics.get("latency_p95_s"))
    in_tok = _num(metrics.get("mean_prompt_tokens"))
    out_tok = _num(metrics.get("mean_completion_tokens"))
    vram = _num(metrics.get("vram_peak_gb"))
    n_docs = 20  # eval_v1 record count (the reference set)

    # Representative per-document latency = median (p50). Labeled as such.
    rep_latency = lat_p50
    throughput = (3600.0 / rep_latency) if rep_latency else None  # docs/hour, NUM_PARALLEL=1

    # Capacity example: 1 000 documents/day.
    per_doc_s = rep_latency
    day_s = (per_doc_s * 1000) if per_doc_s else None
    day_min = (day_s / 60.0) if day_s else None

    # Order-of-magnitude energy: 1 000 docs/day × per-doc-seconds × board power.
    day_kwh = (day_s * BOARD_POWER_KW / 3600.0) if day_s else None

    vram_source = metrics.get("vram_source")
    vram_line = (
        f"{vram:.2f} GB" + (f" (source: `{vram_source}`)" if vram_source else "")
        if vram is not None
        else "not measured (CPU run — `lineage.gpu` is null)"
    )
    gpu_s_line = (
        f"{_fmt(rep_latency)} s/document" if is_gpu
        else "n/a (CPU run — reported as CPU-seconds, not GPU-seconds)"
    )

    model = lineage.get("model_name", "n/a")
    ollama = lineage.get("ollama_version", "n/a")
    pyver = lineage.get("python_version", "n/a")
    seed = lineage.get("seed", "n/a")

    lines: list[str] = []
    a = lines.append
    a("# Cost and resources (PLAN.md §14.5)")
    a("")
    a("> **Generated file — do not edit by hand.** Produced by")
    a("> `scripts/generate_resources.py` (run `make facts`) from the committed")
    a(f"> reference run `{ref}` (`artifacts/reference/{ref}/`). Regenerate after a")
    a("> new reference lands so this doc never drifts from the artifacts it describes.")
    a("")
    a("## Environment")
    a("")
    a(f"- Model: **{model}** (Ollama {ollama})")
    a(f"- Compute: **{gpu_label}**")
    a(f"- Python {pyver}; sampling seed {seed} (temperature 0, top_k 1 — deterministic)")
    a(f"- Reference set: `{ref}` ({n_docs} documents)")
    a("")
    a("## Per-document cost")
    a("")
    a("| Metric | Value |")
    a("|---|---|")
    a(f"| Mean input tokens | {_fmt(in_tok, 0)} |")
    a(f"| Mean output tokens | {_fmt(out_tok, 0)} |")
    a(f"| Latency p50 (median) | {_fmt(lat_p50)} s |")
    a(f"| Latency p95 | {_fmt(lat_p95)} s |")
    a(f"| VRAM peak | {vram_line} |")
    a(f"| {('GPU' if is_gpu else 'CPU')}-seconds per document | {gpu_s_line} |")
    a("")
    a("## Throughput and queue policy")
    a("")
    a(f"- **Throughput at `NUM_PARALLEL=1`:** ≈ {_fmt(throughput, 1)} documents/hour")
    a(f"  (= 3600 s / median latency {_fmt(lat_p50)} s). The service is single-flight")
    a("  (`asyncio.Semaphore(1)` around the LLM call for VRAM exclusivity), so")
    a("  throughput scales only by adding replicas, not by raising concurrency.")
    a("- **Queue policy:** a request that cannot acquire the LLM slot within")
    a(f"  `LLM_MAX_QUEUE_WAIT_S` = {LLM_MAX_QUEUE_WAIT_S:.0f} s gets `503 busy` with")
    a("  `Retry-After: 1` (clients back off and retry).")
    a(f"- **Input limit:** `MAX_INPUT_CHARS` = {MAX_INPUT_CHARS:,} chars (larger bodies")
    a("  are rejected before the LLM call).")
    a("")
    a("## Capacity example")
    a("")
    if day_min is not None:
        a(f"- **1 000 documents/day** ≈ {_fmt(day_min, 1)} "
          f"{('GPU' if is_gpu else 'CPU')}-minutes of model time")
        a(f"  (1 000 × {_fmt(lat_p50)} s median latency).")
        if day_kwh is not None:
            a(f"- **Order-of-magnitude energy:** 1 000 docs/day ≈ "
              f"{day_kwh:.2f} kWh/day at ~{BOARD_POWER_KW} kW board power "
              f"(a bound, not a metered figure).")
    else:
        a("- Not computable (no latency in the reference metrics).")
    a("")
    a("## Cost")
    a("")
    a("- **Subscription cost: zero.** Local inference on owned hardware; there is no")
    a("  per-token API bill. The only recurring cost is electricity, bounded above.")
    a("- No false monetary precision is claimed: the energy figure is an")
    a("  order-of-magnitude bound from board power, not a metered reading.")
    a("")
    a("## Data honesty")
    a("")
    a(f"- This reference run is **{gpu_label}**. "
      + ("VRAM and GPU-seconds are reported from the run." if is_gpu
         else "VRAM peak and GPU-seconds are therefore **not measured** and are "
              "reported as such rather than invented."))
    a("- Throughput uses the **median (p50)** latency as the representative")
    a("  per-document latency; the p95 is reported separately for the tail.")
    a("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ref", default="v2@eval_v1",
                    help="reference key under artifacts/reference/ (default v2@eval_v1)")
    ap.add_argument("--out", default=str(OUT), help="output path (default docs/resources.md)")
    args = ap.parse_args()

    metrics, lineage = load(args.ref)
    text = build(args.ref, metrics, lineage)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out} (from reference {args.ref})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
