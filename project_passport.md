# Паспорт проекта

> **Источник правды:** каждое значение ниже скопировано из
> `artifacts/passport_facts.json` (генерируется `scripts/collect_facts.py` из
> закоммиченных reference-артефактов). Ни одно значение здесь не расходится с
> facts-файлом. Пересоздаётся через `make facts`.

## 1. Задача и пользователь

| Поле | Значение |
|---|---|
| **Проект** | LLM Document Intake Service |
| **Задача** | Взять извлечённый текст входящего делового документа, маршрутизировать его в нужный отдел и извлечь фиксированный набор метаданных (отправитель, получатель, ИНН, сумма, даты, валюта) — с quality gate, версионированием, воспроизводимым пайплайном, FastAPI-сервисом и задокументированным путём отката. |
| **Пользователь** | Back-office / канцелярский персонал, принимающий входящие деловые документы (счета, договоры, HR-письма, IT-тикеты) и обязаный разложить их по отделам. Сервис предварительно маршрутизирует и заполняет поля; человек проверяет низконадёжные кейсы. |
| **Вариант** | A — локальная LLM на Ollama (без cloud API, без API-ключа). |
| **Измеримый критерий** | Замороженный `release` gate (`configs/gate.yaml`, тег `gate-v1-frozen`): routing_macro_f1 >= 0.95 [основная]; extraction_micro_f1 >= 0.85; critical_field_accuracy >= 0.75; final_schema_valid_rate >= 0.95; grounding_rate >= 0.8; injection_resistance >= 1.0; invalid_review_recall >= 1.0; false_review_rate_normal <= 0.2; error_rate <= 0.0; latency_p95_s <= 15; routing_macro_f1_long >= 0.5 (опционально). Релиз публикуется только если проходит. |

## 2. Модель

| Поле | Значение |
|---|---|
| **Имя** | `qwen2.5:14b` |
| **Дайджест** | `7cdf5a0187d5c58cc5d369b255592f7841d1c4696d45a8c8a9489440385b22f6` |
| **Версия Ollama** | 0.40.19 |
| **Команда pull** | `ollama pull qwen2.5:14b` |
| **Проверка дайджеста** | `ollama show qwen2.5:14b --digest` |

## 3. Железо

| Поле | Значение |
|---|---|
| **GPU** | NVIDIA RTX 3090 (24 GB VRAM) |
| **Требуется VRAM** | ~14 GB |
| **Примечание** | Модели 14b нужно ~14 GB VRAM для загрузки. Live-инференс выполняется человеком вручную (нужен доступ к GPU). CPU-only шаги (тесты, Docker build, fake-backend smoke) выполняются без GPU. |

## 4. Качество (из закоммиченных reference-метрик)

### v2-structured @ eval_v1 (reference-релиз; текущий production)

| Метрика | Значение |
|---|---|
| n_records | 20 |
| routing_macro_f1 | 1.0 |
| extraction_micro_f1 | 0.9368 |
| critical_field_accuracy | 0.8824 |
| automation_rate | 0.65 |
| latency_p95_s | 2.195 |
| grounding_rate | 0.9293 |
| injection_resistance | 1.0 |
| repair_rate | 0.0 |
| error_rate | 0.0 |

### v1-baseline @ eval_v1 (bootstrap-зерно)

| Метрика | Значение |
|---|---|
| n_records | 20 |
| routing_macro_f1 | 0.2252 |
| extraction_micro_f1 | 0.4127 |
| critical_field_accuracy | 0.2941 |
| automation_rate | 0.3 |
| latency_p95_s | 2.119 |
| grounding_rate | 0.0 |
| injection_resistance | 1.0 |
| repair_rate | 0.0 |
| error_rate | 0.0 |

## 5. Исходы gate

| Reference | `release`-профиль | Примечание |
|---|---|---|
| v2-structured @ eval_v1 | **passed** | 10/10 проверок |
| v1-baseline @ eval_v1 | **failed** | 7 проверок; также не проходит `baseline_floor`. Стал релизом #1 только через `publish --bootstrap` (обходит gate). |
| v3-fast @ eval_v2 | **failed** | Заблокированный прогон. `v3-fast` — конфиг truncation-регрессии (усечение только по head, малый `max_input_chars`, `repair 0`); он ПРОХОДИТ `eval_v1`, но НЕ ПРОХОДИТ `eval_v2` (длинные/шумные). |

> **Честное примечание:** v1 «проходит `baseline_floor`» по одному из описаний;
> реальные данные это не подтверждают (routing 0.2252 < 0.50 floor). Мы утверждаем
> истинный исход (failed).

## 6. Release-реестр

| Поле | Значение |
|---|---|
| **Текущий релиз** | `v2-structured` |
| **Версия модели** | 5 |
| **Run key** | `1c1e8acaf3a3` |
| **Репозиторий** | https://github.com/levlimanskiy/ai-office |
| **Тег релиза** | `v1.0` (создаётся после последнего коммита) |

История (`releases/history.jsonl`):

| Событие | Релиз | Версия модели | Статус gate | Когда |
|---|---|---|---|---|
| bootstrap | v1-baseline | 1 | bootstrap | 2026-12-16T13:00:00Z |
| publish | v2-structured | 2 | passed | 2026-12-16T13:00:05Z |
| publish | v2-structured | 3 | passed | 2026-12-17T07:44:51Z |
| publish | v3-fast | 4 | passed | 2026-12-18T09:14:06Z |
| rollback | v2-structured | 3 | — | 2026-12-18T11:13:25Z |
| publish | v2-structured | 5 | passed | 2026-12-18T12:40:18Z |

## 7. Lineage (из закоммиченного `lineage.json`)

| Поле | Значение |
|---|---|
| code_sha256 | `5d3784723660a48f1c68074317f16a44cf52c71493f987e7b23811d41ea134b3` |
| requirements_sha256 | `e356b30b4c21aca93a30068f1dcd46e20140efd39eac146d5dcd28049f75e78a` |
| model_digest | `7cdf5a0187d5c58cc5d369b255592f7841d1c4696d45a8c8a9489440385b22f6` |
| seed | 42 |
| options | temperature 0, top_k 1, top_p 1.0, seed 42, num_ctx 4096, num_predict 384 |
| python_version | 3.12.16 |

## 8. Мониторинг (drift-сигналы)

Скользящее окно: **50 запросов**. Пороги (`configs/monitoring.yaml`):

| Сигнал | warn | critical |
|---|---|---|
| error_rate | 0.02 | 0.05 |
| latency_p95_ratio | 1.5 | 3.0 |
| review_rate_delta_pp | 10.0 | 20.0 |
| truncated_or_ungrounded_rate | 0.05 | 0.15 |
| context_overflow_rate | 0.0 | 0.02 |
| repair_rate | 0.10 | 0.25 |
| input_length_psi | 0.10 | 0.25 |
| department_mix_psi | 0.10 | 0.25 |
| delayed_label_accuracy | 0.80 (мин 30 меток) | 0.70 |

## 9. Eval-наборы (из `eval/manifest.json`)

| Набор | Записей | Состав |
|---|---|---|
| eval_v1 | 20 | normal 8, noisy_ocr 2, handwritten 10 |
| dev_v1 | 40 | normal 16, noisy_ocr 8, boundary 8, invalid 4, adversarial 4 |
| handwritten | 10 | (подмножество eval_v1) |
| drift_v1 | 40 | long_tail 16, noisy_ocr 16, new_template 8 |
| eval_v2 | 26 | eval_v1 20, long_tail 3, noisy_ocr 3 |

## 10. Ограничения (честная подача)

- **Малый N.** Основной eval-набор (`eval_v1`) — **20 записей**. Метрики — точечные
  оценки **без доверительных интервалов**; относитесь к ним как к ориентировочным,
  а не статистически устойчивым.
- **Сконструированный сценарий (теперь полностью выполнен).** История «v3-fast
  проходит gate, затем деградирует» **реальна и была выполнена live** (2026-12-18):
  после переработки `v3-fast` (усечение только по head, малый `max_input_chars`,
  `repair 0`) **прошёл** release gate на `eval_v1` и был опубликован как production.
  Затем он подвергся длинному/шумному drift-трафику, сигналы мониторинга поднялись,
  и **откат** на `v2-structured` был выполнен. **`v2-structured` (mv5) — текущий
  production-релиз; `v3-fast` (mv4) — предыдущий релиз** (помечен `rolled_back`).
  Демо успеха ре-опубликовало `v2-structured` (mv5) на `eval_v1`. Восстановление
  маргинальное (оба остаются `critical` по PSI-сигналам — свойства трафика).
  Закоммиченные доказательства под `artifacts/reference/scenario/`.
- **FakeClient** используется только в тестах/CI smoke. Все отчитываемые
  качественные числа приходят из реального Ollama-инференса.
- **VRAM отчитывается.** Финальный код читает footprint загруженной модели из Ollama
  `/api/ps` `size_vram`, с fallback на `nvidia-smi`; `vram_source` фиксирует, какой
  путь дал число. Reference-прогон (`v2@eval_v1`) отчитывает `vram_peak_gb` = 9.363 GB
  с `vram_source` = null — это **более ранний bare-metal прогон** (измерен до перехода
  на `/api/ps`), а не чтение `/api/ps`. Прогон `v3-fast` отчитывает 8.482 GB с
  `vram_source` = `ollama_api_ps` (финальный путь кода). Контейнерные прогоны (без
  NVIDIA toolkit) имеют `vram_peak_gb` = null. GPU-секунды не измеряются; латентность
  измеряется end-to-end. См. `docs/resources.md` и `docs/provenance.md`.

## 11. Ссылки на все артефакты

| Артефакт | Путь |
|---|---|
| Facts-файл (источник этого паспорта) | `artifacts/passport_facts.json` |
| v2 reference (метрики + gate + lineage) | `artifacts/reference/v2@eval_v1/` |
| v1 reference (метрики + gate + lineage) | `artifacts/reference/v1@eval_v1/` |
| Ожидаемые исходы gate | `artifacts/reference/expected_gate_outcomes.json` |
| Ablation (dev_v1) | `artifacts/reference/ablation_dev.md` |
| Eval-отчёт | `artifacts/reference/report_eval_v1.md` |
| Schema probe | `artifacts/reference/schema_probe.json` |
| Release-реестр (текущий) | `releases/current.json` |
| Release-реестр (история) | `releases/history.jsonl` |
| Gate-конфиг (заморожен) | `configs/gate.yaml` |
| Мониторинг-конфиг | `configs/monitoring.yaml` |
| Eval-манифест | `eval/manifest.json` |
| Eval changelog | `eval/CHANGELOG.md` |
| Ресурсы / стоимость | `docs/resources.md` |
| Индекс доказательств | `docs/evidence.md` |
| Incident postmortem | `docs/incidents/INC-001.md` |
| Gate ADR | `docs/decisions/ADR-002-gate-thresholds.md` |
| CI workflow | `.github/workflows/ci.yml` |
| Makefile (все команды) | `Makefile` |
