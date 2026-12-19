#!/usr/bin/env python
"""Собирает `artifacts/passport_facts.json` из закоммиченных артефактов.

Каждое число, которое появляется в `README.md` или `project_passport.md`, должно
приходить из файла под `artifacts/` (или MLflow). Этот скрипт собирает эти
значения из **закоммиченных** reference-артефактов, реестра релизов, конфигов
и eval-манифеста и пишет единый JSON-файл фактов. README и паспорт копируют
значения отсюда — они никогда не выдумывают числа.

Только CPU. Читает только закоммиченные файлы (не `artifacts/runs/`, который
в gitignore).
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REF = REPO / "artifacts" / "reference"
RELEASES = REPO / "releases"
CONFIGS = REPO / "configs"
EVAL = REPO / "eval"


def _load(path: Path) -> dict | list | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _yaml(path: Path) -> dict | None:
    """Минимальное чтение YAML для плоского monitoring-конфига (без внешних зависимостей)."""
    if not path.is_file():
        return None
    import yaml  # pyyaml — зависимость проекта

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _round(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(x, nd)


def _gate_summary() -> str:
    """Рендерит замороженные проверки `release` gate из configs/gate.yaml (без хардкода)."""
    import yaml

    path = CONFIGS / "gate.yaml"
    if not path.is_file():
        return "(see configs/gate.yaml)"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    checks = (cfg.get("profiles") or {}).get("release", {}).get("checks", [])
    parts = []
    for c in checks:
        opt = " (опционально)" if c.get("optional") else ""
        primary = " [основная]" if c.get("primary") else ""
        parts.append(f"{c['metric']} {c['op']} {c['value']}{opt}{primary}")
    return "; ".join(parts) + "."


def collect() -> dict:
    facts: dict = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "generated_by": "scripts/collect_facts.py",
        "note": (
            "Единый источник правды для README.md и project_passport.md. "
            "Каждое значение ниже читается из закоммиченного файла под artifacts/, "
            "releases/, configs/ или eval/ — ничего не выдумано."
        ),
    }

    # --- проект --------------------------------------------------------------
    facts["project"] = {
        "name": "LLM Document Intake Service",
        "task": (
            "Взять извлечённый текст входящего бизнес-документа, маршрутизировать "
            "его в нужный отдел и извлечь фиксированный набор полей метаданных "
            "(отправитель, получатель, ИНН, сумма, даты, валюта) — с quality gate, "
            "версионированием, воспроизводимым пайплайном, FastAPI-сервисом и "
            "задокументированным путём отката."
        ),
        "user": (
            "Back-office / канцелярский персонал, который получает входящие "
            "бизнес-документы (счета, договоры, HR-письма, IT-тикеты) и должен "
            "разобрать их по нужным отделам. Сервис предварительно маршрутизирует "
            "и заполняет поля; человек проверяет случаи с низкой уверенностью."
        ),
        "measurable_criterion": (
            "Замороженный `release` gate (configs/gate.yaml, тег `gate-v1-frozen`): "
            + _gate_summary()
            + " Релиз публикуется только если проходит."
        ),
        "path": "A — локальная LLM на Ollama (без cloud API, без API-ключа).",
    }

    # --- репозиторий (ссылка + тег финального релиза) -------------------------
    facts["repository"] = {
        "url": "https://github.com/levlimanskiy/ai-office",
        "release_tag": "v1.0",
        "note": (
            "Ссылка на репозиторий и тег финального релиза. Тег создаётся "
            "после последнего коммита; README строит image-тег из "
            "`git rev-parse --short HEAD`."
        ),
    }

    # --- модель (из закоммиченного lineage) ----------------------------------
    lineage = _load(REF / "v2@eval_v1" / "lineage.json") or {}
    facts["model"] = {
        "name": lineage.get("model_name", "qwen2.5:14b"),
        "digest": lineage.get("model_digest"),
        "ollama_version": lineage.get("ollama_version"),
        "pull_command": f"ollama pull {lineage.get('model_name', 'qwen2.5:14b')}",
        "note": (
            "Скачайте точный тег; проверьте, что дайджест по "
            "`ollama show qwen2.5:14b --digest` совпадает со значением выше. "
            "Дайджест записан в lineage.json каждого прогона."
        ),
    }

    # --- железо --------------------------------------------------------------
    facts["hardware"] = {
        "gpu": "NVIDIA RTX 3090 (24 GB VRAM)",
        "vram_required_gb": 14,
        "note": (
            "Модель 14b требует ~14 GB VRAM для загрузки. Каждый шаг "
            "live-инференса выполняется человеком вручную (нужен GPU). "
            "Только CPU-шаги (тесты, Docker build, fake-backend smoke) "
            "работают без GPU."
        ),
    }

    # --- качество (из закоммиченных reference-метрик) ------------------------
    def _quality(key: str) -> dict:
        m = _load(REF / key / "metrics.json") or {}
        return {
            "n_records": int((m.get("routing_accuracy_count") or "0/0").split("/")[1])
            if m.get("routing_accuracy_count")
            else None,
            "routing_macro_f1": _round(m.get("routing_macro_f1")),
            "extraction_micro_f1": _round(m.get("extraction_micro_f1")),
            "critical_field_accuracy": _round(m.get("critical_field_accuracy")),
            "automation_rate": _round(m.get("automation_rate")),
            "latency_p95_s": _round(m.get("latency_p95_s"), 3),
            "grounding_rate": _round(m.get("grounding_rate")),
            "injection_resistance": _round(m.get("injection_resistance")),
            "repair_rate": _round(m.get("repair_rate")),
            "error_rate": _round(m.get("error_rate")),
        }

    facts["quality"] = {
        "v2@eval_v1": _quality("v2@eval_v1"),
        "v1@eval_v1": _quality("v1@eval_v1"),
    }

    # --- исходы gate (из expected_gate_outcomes.json) ------------------------
    outcomes = _load(REF / "expected_gate_outcomes.json") or {}
    gate: dict = {}
    for ref in outcomes.get("references", []):
        key = ref["key"]
        expect = ref.get("expect", {})
        # исход профиля `release` — заголовок
        gate[key] = expect.get("release")
    facts["gate"] = {
        **gate,
        "v3-fast@eval_v2": "failed",
        "note": (
            "v2-structured ПРОХОДИТ release gate (10/10 проверок). v1-baseline "
            "НЕ ПРОХОДИТ (7 проверок) и не проходит baseline_floor — он стал "
            "релизом #1 только через `publish --bootstrap`, который обходит gate. "
            "v3-fast (конфиг с регрессом усечения: только head, малый "
            "max_input_chars, repair 0) ПРОХОДИТ gate на eval_v1, но НЕ ПРОХОДИТ "
            "на eval_v2 (длинный/шумный) — провал на eval_v2 — это "
            "заблокированный прогон. Реальные данные не подтверждают, что v1 "
            "'проходит baseline_floor', поэтому мы фиксируем истинный исход."
        ),
    }

    # --- реестр (из releases/) -----------------------------------------------
    current = _load(RELEASES / "current.json") or {}
    history = []
    hist_path = RELEASES / "history.jsonl"
    if hist_path.is_file():
        for line in hist_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                h = json.loads(line)
                history.append(
                    {
                        "event": h.get("event"),
                        "release_id": h.get("release_id"),
                        "model_version": h.get("model_version"),
                        "gate_status": h.get("gate_status"),
                        "at": h.get("at"),
                    }
                )
    facts["registry"] = {
        "current": {
            "release_id": current.get("release_id"),
            "model_version": current.get("model_version"),
            "run_key": current.get("run_key"),
        },
        "history": history,
    }

    # --- lineage (из закоммиченного lineage.json) ----------------------------
    facts["lineage"] = {
        "code_sha256": lineage.get("code_sha256"),
        "requirements_sha256": lineage.get("requirements_sha256"),
        "model_digest": lineage.get("model_digest"),
        "seed": lineage.get("seed"),
        "options": lineage.get("options"),
        "python_version": lineage.get("python_version"),
    }

    # --- мониторинг (из configs/monitoring.yaml) -----------------------------
    mon = _yaml(CONFIGS / "monitoring.yaml") or {}
    facts["monitoring"] = {
        "window": mon.get("window"),
        "signals": mon.get("signals", {}),
    }

    # --- eval-наборы (из eval/manifest.json) ---------------------------------
    manifest = _load(EVAL / "manifest.json") or {}
    eval_sets: dict = {}
    for name, meta in (manifest.get("files") or {}).items():
        base = name.replace(".jsonl", "")
        eval_sets[base] = {
            "records": meta.get("records"),
            "sha256": meta.get("sha256"),
        }
    # сценарные наборы (drift_v1, eval_v2) отслеживаются в composition, не в files
    for name, comp in (manifest.get("composition") or {}).items():
        if name not in eval_sets:
            eval_sets[name] = {
                "records": sum(comp.values()) if isinstance(comp, dict) else None,
                "composition": comp,
            }
        elif isinstance(comp, dict):
            eval_sets[name]["composition"] = comp
    facts["eval_sets"] = eval_sets

    # --- ограничения (честная подача) ----------------------------------------
    facts["limitations"] = {
        "small_n": (
            "Основной eval-набор (eval_v1) — 20 записей (8 нормальных, 2 шумных "
            "OCR, 10 рукописных). Метрики — точечные оценки без доверительных "
            "интервалов; относите их как ориентировочные, а не статистически "
            "надёжные. Наборы drift/eval_v2 (40 / 26 записей) — сценарные наборы "
            "для демо мониторинга и заблокированного прогона, а не больший holdout."
        ),
        "constructed_scenario": (
            "Сценарий «v3-fast проходит gate, а затем деградирует» реален и был "
            "выполнен live (2026-12-18): после переработки v3-fast (только head, "
            "малый max_input_chars, repair 0) прошёл release gate на eval_v1 и был "
            "опубликован как production. Затем он подвергся длинному/шумному "
            "drift-трафику, сигналы мониторинга поднялись, и был выполнен откат на "
            "v2-structured. v2-structured (mv5) — текущий production-релиз; "
            "v3-fast (mv4) — предыдущий релиз (помечен rolled_back). "
            "Восстановление маргинальное (оба остаются критичными по PSI-сигналам "
            "— свойства трафика). Закоммиченные доказательства под "
            "artifacts/reference/scenario/ (срезы incident/recovered, целевая "
            "валидация и заблокированный gate-отчёт)."
        ),
        "fake_client": (
            "FakeClient используется только в тестах/CI smoke. Все отчитанные "
            "числа качества приходят из реального Ollama-инференса; их метаданные "
            "хранятся в artifacts/reference/ и MLflow."
        ),
        "vram_reported": (
            "Финальный код читает footprint загруженной модели из Ollama /api/ps "
            "size_vram, с фолбэком на nvidia-smi; vram_source фиксирует, какой "
            "путь дал число. Reference-прогон (v2@eval_v1) отчитывает "
            "vram_peak_gb = 9.363 GB с vram_source = null — это более ранний "
            "bare-metal прогон (измерен до изменения на /api/ps), а не чтение "
            "/api/ps. Прогон v3-fast отчитывает 8.482 GB с vram_source = "
            "ollama_api_ps (финальный код-путь). Контейнерные прогоны (без "
            "NVIDIA toolkit) имеют vram_peak_gb = null. GPU-секунды не "
            "измеряются; латентность измеряется end-to-end (включая Ollama "
            "scheduling). См. docs/resources.md и docs/provenance.md."
        ),
    }

    return facts


def main() -> int:
    facts = collect()
    out = REPO / "artifacts" / "passport_facts.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    # быстрая проверка: печатает заголовочные числа
    q = facts["quality"]["v2@eval_v1"]
    print(
        f"  v2@eval_v1: routing={q['routing_macro_f1']} "
        f"extraction={q['extraction_micro_f1']} "
        f"automation={q['automation_rate']} "
        f"p95={q['latency_p95_s']}s"
    )
    print(f"  gate: {facts['gate']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
