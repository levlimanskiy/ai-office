#!/usr/bin/env python3
"""generate_resources.py — пишет docs/resources.md из eval-артефактов

Документ «cost & resources» *генерируется*, а не пишется вручную: он читает
metrics.json + lineage.json закоммиченного reference-прогона и выводит
стоимость на документ, throughput, queue-политику, пример ёмкости и оценку
энергии по порядку. Перезапускайте через make facts после нового
reference, чтобы документ не отставал от артефактов, которые он описывает

Честность данных: reference-прогон может быть CPU (lineage.gpu == null). В
этом случае VRAM peak и «GPU-секунды» отчитываются как *не измерено (CPU
прогон)*, а не выдумываются. Throughput использует медианную (p50) latency как
представительную latency на документ и это указано. Без ложной денежной
точности — подписка бесплатна, а оценка энергии — порядок по board power
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REF_DIR = REPO / "artifacts" / "reference"
OUT = REPO / "docs" / "resources.md"

LLM_MAX_QUEUE_WAIT_S = 20.0
MAX_INPUT_CHARS = 30000
BOARD_POWER_KW = 0.35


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
    n_docs = 20

    rep_latency = lat_p50
    throughput = (3600.0 / rep_latency) if rep_latency else None

    per_doc_s = rep_latency
    day_s = (per_doc_s * 1000) if per_doc_s else None
    day_min = (day_s / 60.0) if day_s else None

    day_kwh = (day_s * BOARD_POWER_KW / 3600.0) if day_s else None

    vram_source = metrics.get("vram_source")
    vram_line = (
        f"{vram:.2f} GB" + (f" (source: `{vram_source}`)" if vram_source else "")
        if vram is not None
        else "не измерено (CPU-прогон — `lineage.gpu` = null)"
    )
    gpu_s_line = (
        f"{_fmt(rep_latency)} s/документ" if is_gpu
        else "n/a (CPU-прогон — отчитано как CPU-секунды, а не GPU-секунды)"
    )

    model = lineage.get("model_name", "n/a")
    ollama = lineage.get("ollama_version", "n/a")
    pyver = lineage.get("python_version", "n/a")
    seed = lineage.get("seed", "n/a")

    lines: list[str] = []
    a = lines.append
    a("# Стоимость и ресурсы")
    a("")
    a("> **Генерируемый файл — не редактировать вручную.** Создаётся")
    a("> `scripts/generate_resources.py` (запуск `make facts`) из закоммиченного")
    a(f"> reference-прогона `{ref}` (`artifacts/reference/{ref}/`). Пересоздавайте после")
    a("> нового reference, чтобы документ не отставал от описываемых артефактов.")
    a("")
    a("## Окружение")
    a("")
    a(f"- Модель: **{model}** (Ollama {ollama})")
    a(f"- Вычисления: **{gpu_label}**")
    a(f"- Python {pyver}; seed сэмплинга {seed} (temperature 0, top_k 1 — детерминированно)")
    a(f"- Reference-набор: `{ref}` ({n_docs} документов)")
    a("")
    a("## Стоимость на документ")
    a("")
    a("| Метрика | Значение |")
    a("|---|---|")
    a(f"| Средние входные токены | {_fmt(in_tok, 0)} |")
    a(f"| Средние выходные токены | {_fmt(out_tok, 0)} |")
    a(f"| Латентность p50 (медиана) | {_fmt(lat_p50)} s |")
    a(f"| Латентность p95 | {_fmt(lat_p95)} s |")
    a(f"| VRAM peak | {vram_line} |")
    a(f"| {('GPU' if is_gpu else 'CPU')}-секунды на документ | {gpu_s_line} |")
    a("")
    a("## Throughput и queue-политика")
    a("")
    a(f"- **Throughput при `NUM_PARALLEL=1`:** ≈ {_fmt(throughput, 1)} документов/час")
    a(f"  (= 3600 s / медианная латентность {_fmt(lat_p50)} s). Сервис single-flight")
    a("  (`asyncio.Semaphore(1)` вокруг LLM-вызова для эксклюзивности VRAM), поэтому")
    a("  throughput растёт только добавлением реплик, а не повышением конкурентности.")
    a("- **Queue-политика:** запрос, не получивший LLM-слот в пределах")
    a(f"  `LLM_MAX_QUEUE_WAIT_S` = {LLM_MAX_QUEUE_WAIT_S:.0f} s, получает `503 busy` с")
    a("  `Retry-After: 1` (клиенты откладываются и повторяют).")
    a(f"- **Лимит входа:** `MAX_INPUT_CHARS` = {MAX_INPUT_CHARS:,} символов (большие тела")
    a("  отклоняются до LLM-вызова).")
    a("")
    a("## Пример ёмкости")
    a("")
    if day_min is not None:
        a(f"- **1 000 документов/день** ≈ {_fmt(day_min, 1)} "
          f"{('GPU' if is_gpu else 'CPU')}-минут модельного времени")
        a(f"  (1 000 × {_fmt(lat_p50)} s медианная латентность).")
        if day_kwh is not None:
            a(f"- **Энергия по порядку:** 1 000 docs/день ≈ "
              f"{day_kwh:.2f} kWh/день при ~{BOARD_POWER_KW} kW board power "
              f"(верхняя оценка, а не счётчик).")
    else:
        a("- Не вычисляется (нет латентности в reference-метриках).")
    a("")
    a("## Стоимость")
    a("")
    a("- **Стоимость подписки: ноль.** Локальный инференс на своём железе;")
    a("  per-token API-счёта нет. Единственная регулярная стоимость — электричество,")
    a("  ограниченное сверху.")
    a("- Ложная денежная точность не заявляется: оценка энергии —")
    a("  верхняя оценка по board power, а не счётчик.")
    a("")
    a("## Честность данных")
    a("")
    a(f"- Этот reference-прогон — **{gpu_label}**. "
      + ("VRAM и GPU-секунды отчитаны из прогона." if is_gpu
         else "VRAM peak и GPU-секунды поэтому **не измерены** и отчитываются "
              "как таковые, а не выдумываются."))
    a("- Throughput использует **медианную (p50)** латентность как")
    a("  представительную на документ; p95 отчитывается отдельно для хвоста.")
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
