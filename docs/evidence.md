# Индекс доказательств

> Это единый индекс всех доказательств проекта. Каждая запись ссылается на файл,
> где они хранятся. Закоммиченные артефакты под `artifacts/reference/`
> (включая `artifacts/reference/scenario/` для мониторинга + Airflow) и
> `test_results/` — это **оцениваемые** доказательства; gitignored-каталоги
> (`artifacts/runs/`, `artifacts/monitoring/`, `artifacts/airflow/`, `logs/`) —
> локальное состояние (оригиналы live-прогонов, теперь зеркалируются под
> `artifacts/reference/scenario/`).
>
> **Правило:** каждое число в `README.md` и `project_passport.md` приходит из
> файла, перечисленного здесь, — ничего не выдумано.

## 1. Reference-артефакты (закоммичены — оцениваемые доказательства)

| Что | Путь | Примечание |
|---|---|---|
| v2-structured @ eval_v1 | `artifacts/reference/v2@eval_v1/` | `metrics.json` + `gate_report.json` (passed) + `lineage.json` |
| v1-baseline @ eval_v1 | `artifacts/reference/v1@eval_v1/` | `metrics.json` + `gate_report.json` (failed) + `lineage.json` |
| Ожидаемые исходы gate | `artifacts/reference/expected_gate_outcomes.json` | reference-gate тест проверяет их |
| Ablation (dev_v1) | `artifacts/reference/ablation_dev.md` | V2 vs baseline на dev_v1 |
| Eval-отчёт | `artifacts/reference/report_eval_v1.md` | финальный eval_v1-отчёт |
| Schema probe | `artifacts/reference/schema_probe.json` | Ollama schema probe |
| Passport facts | `artifacts/passport_facts.json` | генерируется `scripts/collect_facts.py` |

## 2. Результаты live-прогонов (закоммичены — live-доказательства)

| # | Путь | Что доказывает |
|---|---|---|
| 1 | `test_results/test_1/` | model pull + дайджест, GPU-проверка, network-лестница |
| 2 | `test_results/test_2/run.log` | Ollama schema probe (чистый JSON `message.content`) |
| 3 | `test_results/test_3/run.log` | bake-off (выбор модели) |
| 4 | `test_results/test_4/run.log` | ablation-лестница (dev_v1) |
| 5 | `test_results/test_5/run.log` | финальный eval_v1 (V2 прошёл, baseline не прошёл) |
| 7 | `test_results/test_7/smoke.log` | live `/predict` golden-проверка (реальный Ollama) |
| 8 | `test_results/test_8/evidence.log` | Airflow: 4 демо (граф, success, blocked, idempotent) |
| 9 | `artifacts/monitoring/` + `logs/` | мониторинг: healthy ref, drift, incident, target-validation, blocked (см. §3) |

## 3. Доказательства мониторинга (закоммичены — сценарий)

> Live-доказательства, которые ранее были в gitignore под `artifacts/monitoring/`,
> теперь **закоммичены** под `artifacts/reference/scenario/monitoring/`, чтобы
> были доступны в репозитории. Gitignored-оригиналы остаются как локальное состояние.

| Пункт | Что | Закоммиченный путь | Примечание |
|---|---|---|---|
| — | Healthy reference | `artifacts/reference/scenario/monitoring/healthy_v2.md` | `overall: warn` на healthy-срезе (12-17) |
| — | Drift replay summary | `artifacts/reference/scenario/monitoring/replay_summary.json` | 40/40 ok, routing_accuracy 0.975 (12-17) |
| — | Incident detection (v3-fast) | `artifacts/reference/scenario/monitoring/incident_v3fast.md` | `overall: critical` на drift-срезе (truncated 0.35, input-len PSI 3.80, dept-mix PSI 1.52) — 12-18 |
| — | Incident detection (superseded) | `artifacts/reference/scenario/monitoring/incident_v3.md` | `overall: critical` на drift-срезе (12-17; оставлен для audit trail) |
| — | Target validation (v2 vs v3-fast на drift) | `artifacts/reference/scenario/gate/t5_drift_v2-structured_metrics.json` + `t5_drift_v3-fast_metrics.json` | v2 `routing_macro_f1` 0.971 vs v3-fast 0.155 на `drift_v1` (12-18) |
| — | Post-rollback recovery (v2-structured) | `artifacts/reference/scenario/monitoring/recovered_v2.md` | `overall: critical` (truncated 0.325; PSI-сигналы без изменений — свойства трафика) — 12-18 |
| — | Incident postmortem | `docs/incidents/INC-001.md` | переписан из измеренных данных |

## 4. Airflow-доказательства (закоммичены — DAG-демо)

> DAG-run доказательства, которые ранее были в gitignore под `artifacts/airflow/`,
> теперь **закоммичены** под `artifacts/reference/scenario/airflow/`.

| Пункт | Что | Закоммиченный путь | Примечание |
|---|---|---|---|
| — | Blocked gate report (v3-fast на eval_v2) | `artifacts/reference/scenario/gate/blocked_v3fast_eval_v2_gate_report.json` + `blocked_v3fast_eval_v2_metrics.json` | **FAILED** — `critical_field_accuracy` 0.739 < 0.75 (`routing_macro_f1` прошла на 1.0); прогон `f9c032ce35f3`, 12-18 |
| — | Blocked DAG run (12-17 pass) | `artifacts/reference/scenario/airflow/03_blocked_states.txt` + `03_blocked_current.json.sha256` | `validate` не проходит → `publish` = `upstream_failed`; `current.json` без изменений. **12-17 07:57, до переработки** — Airflow re-run 12-18 |
| — | Success run | `artifacts/reference/scenario/airflow/02_success_states.txt` + `02_success_current.json.sha256` | v2 проходит gate → опубликован (12-17) |
| — | Rerun (idempotent) | `artifacts/reference/scenario/airflow/04_rerun_states.txt` + `04_rerun_current.json.sha256` | вторая публикация — no-op (12-17) |
| — | Dependency graph | `artifacts/reference/scenario/airflow/01_dependencies.txt` | структура DAG (12-17) |
| — | Закоммиченный transcript | `test_results/test_8/evidence.log` | четыре DAG-демо (12-17) |

## 5. Traces и скриншоты

| Что | Путь | Примечание |
|---|---|---|
| MLflow traces | `artifacts/traces/` | per-request traces с версиями release/prompt/schema |
| MLflow screenshots | `artifacts/screenshots/` | registry + run views |

## 6. Как проверить (только CPU, без Ollama)

```bash
make ci-local                 # ruff + secrets + dataset --verify + тесты + docker build + fake smoke
.venv/bin/python -m pytest tests/pipeline/test_reference_gate.py -q   # перепрогоняет gate на закоммиченных метриках
.venv/bin/python scripts/check_no_secrets.py                          # нет секретов в репозитории
.venv/bin/python -m pipeline.dataset --verify                         # хеши манифеста совпадают
make facts                    # пересоздать artifacts/passport_facts.json
```

## 7. Что НЕ является доказательством (честная подача)

- **`v3-fast`** — **сконструированный** сценарий деградации (помечен как таковой).
  После переработки это правдоподобная latency/VRAM «оптимизация» (усечение только
  по head, малый `max_input_chars`, `repair 0`), которая **проходит** gate на
  коротком/чистом `eval_v1` holdout и была опубликована как production.
  **Деградация** на длинном/шумном `drift_v1` трафике и **откат** на
  `v2-structured` затем были **выполнены live** (2026-12-18): `v3-fast` (mv4) теперь
  *предыдущий* релиз (помечен `rolled_back`), а **`v2-structured` (mv5) — текущий
  production-релиз**. Это намеренный регресс усечения. Заблокированный прогон —
  `v3-fast` на `eval_v2` (длинные документы), где он **не проходит** gate по
  `critical_field_accuracy` (0.739 < 0.75) — это отдельное доказательство
  «публикация отклонена».
- **VRAM peak** теперь читается из Ollama `/api/ps → size_vram` и отчитывается в
  `metrics.json` как `vram_peak_gb` + `vram_source`. Это **не** gate-проверка
  (решение автора: gate остаётся как есть; метрика информационная). См.
  `docs/resources.md`.
- **Малый N:** основной eval-набор — 20 записей. Метрики — точечные оценки без
  доверительных интервалов. См. `project_passport.md`.
