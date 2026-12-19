# Сценарные доказательства — индекс файлов

Эта директория хранит **закоммиченные** копии live-доказательств сценария
деградации + отката. Gitignored-оригиналы (`artifacts/monitoring/`,
`artifacts/runs/`, `artifacts/airflow/`, `logs/`) остаются локальным состоянием;
файлы здесь — копии с сохранёнными значениями данных (значения сигналов и метрик
не изменены), так что сценарий верифицируем из репозитория.

**Конечное состояние (2026-12-18):** `v2-structured` (mv3) — production; `v3-fast`
(mv4) — previous, помечен `rolled_back` в MLflow. См. `releases/current.json`
и `releases/history.jsonl`.

## monitoring/

| Файл | Прогон | Дата (UTC) | Релиз | Результат |
|---|---|---|---|---|
| `incident_v3fast.md` | drift-слайс (12-18) | 2026-12-18 11:07 | v3-fast | `overall: critical` (truncated 0.35, input_len PSI 3.80, dept_mix PSI 1.52) |
| `recovered_v2.md` | post-rollback drift-слайс (12-18) | 2026-12-18 11:19 | v2-structured | `overall: critical` (truncated 0.325; PSI-сигналы не изменились — свойства трафика) |
| `incident_v3.md` | **первый проход (заменён)** | 2026-12-17 11:54 | v2-structured | `overall: critical` на drift-слайсе |
| `healthy_v2.md` | **первый проход (заменён)** | 2026-12-17 08:58 | v2-structured | `overall: warn` на healthy-слайсе |
| `replay_summary.json` | **первый проход (заменён)** | 2026-12-17 | — | 40/40 ok, routing_accuracy 0.975 |

> Три файла **первого прохода** — из первого (12-17) мониторингового прохода,
> когда `v2-structured` был production. Они **заменены** файлами 12-18 выше и
> сохранены для аудиторского следа, а не как текущие доказательства.

## gate/

| Файл | Прогон | Дата (UTC) | Релиз | Результат |
|---|---|---|---|---|
| `blocked_v3fast_eval_v2_gate_report.json` | заблокированный прогон (12-18) | 2026-12-18 11:08 | v3-fast на `eval_v2` | **FAILED** — `critical_field_accuracy` 0.739 < 0.75 (`routing_macro_f1` прошёл на 1.0) |
| `blocked_v3fast_eval_v2_metrics.json` | заблокированный прогон (12-18) | 2026-12-18 11:08 | v3-fast на `eval_v2` | полные метрики заблокированного прогона |
| `t5_drift_v2-structured_metrics.json` | валидация цели (12-17) | 2026-12-17 09:01 | v2-structured на `drift_v1` | `routing_macro_f1` 0.971 (hash конфига совпадает с текущим `v2-structured.yaml`) |
| `t5_drift_v3-fast_metrics.json` | валидация цели (12-17) | 2026-12-17 09:04 | v3-fast на `drift_v1` | `routing_macro_f1` 0.155 — **примечание:** этот прогон использовал более ранний конфиг `v3-fast` (hash до редизайна `1ddd3e7c…`); текущий конфиг — `94762bc0…`. V2-сторона — текущий конфиг. |

> **Валидация цели:** на длинном/шумном трафике `drift_v1` v2-structured
> (`routing_macro_f1` 0.971) значительно сильнее v3-fast (0.155) — head-only-обрезка
> рушит routing, когда ключевые факты в хвосте. Это доказательство, что цель отката
> (v2) — лучший релиз на drift.

## airflow/

| Файл | Прогон | Дата (UTC) | Примечания |
|---|---|---|---|
| `01_dependencies.txt` | Airflow-демо (12-17) | 2026-12-17 10:56 | структура DAG |
| `02_success_states.txt` + `.sha256` | Airflow-демо (12-17) | 2026-12-17 10:57 | успешный прогон (v2 проходит gate → опубликован) |
| `03_blocked_states.txt` + `.sha256` | Airflow-демо (12-17) | 2026-12-17 10:57 | **заблокированный прогон (12-17 07:57, до редизайна)** — `validate` падает → `publish` `upstream_failed` |
| `04_rerun_states.txt` + `.sha256` | Airflow-демо (12-17) | 2026-12-17 10:57 | повторный прогон (идемпотентный no-op) |

> Закоммиченные Airflow-доказательства — прогон **12-17** (до редизайна v3-fast).
> Заблокированный прогон **12-18** (v3-fast на `eval_v2`) зафиксирован через прямые
> команды `pipeline.evaluate`/`pipeline.validate` в `gate/` выше, а не через Airflow
> DAG-прогон. Повторный запуск Airflow-демо против текущего состояния — ручной шаг
> (см. таргеты `airflow-*` в Makefile).
