# Паспорт проекта

LLM Document Intake Service: сервис принимает текст входящего делового документа (OCR выполнен заранее), определяет его тип, направляет в нужный отдел и извлекает структурированные метаданные в JSON. Подробности запуска: [README.md](README.md). Значения ниже взяты из закоммиченных артефактов (`artifacts/reference/`, `releases/`, `configs/`, `eval/`) и собраны в `artifacts/passport_facts.json` (`make facts`).

## 1. Задача и версия проекта

| Поле | Значение |
|---|---|
| Задача | По извлечённому тексту документа определить отдел и тип, извлечь фиксированный набор метаданных (отправитель, получатель, ИНН, сумма, даты, валюта) |
| Пользователь | Сотрудник канцелярии или бэк-офиса, который раскладывает входящие документы (счета, договоры, HR-письма, IT-тикеты) по отделам. Сомнительные случаи сервис помечает `needs_review` для ручной проверки |
| Путь | А: локальная LLM на Ollama, без облачного API и ключей |
| Версия проекта | `v2-structured`, версия модели в Registry 5 |
| Репозиторий | https://github.com/levlimanskiy/ai-office |
| Тег | `v1.0` (создаётся после последнего коммита); тег заморозки gate: `gate-v1-frozen` |

## 2. Окружение, данные и версии

| Компонент | Значение |
|---|---|
| Модель | `qwen2.5:14b`, Ollama 0.40.19 |
| Дайджест модели | `7cdf5a0187d5c58cc5d369b255592f7841d1c4696d45a8c8a9489440385b22f6` |
| Получение модели | `ollama pull qwen2.5:14b`, проверка: `ollama show qwen2.5:14b --digest` |
| Параметры генерации | temperature 0, top_k 1, top_p 1.0, seed 42, num_ctx 4096, num_predict 384 |
| Промпт и схема | prompt `v2` (`prompts/v2/`), schema `v2` |
| Python | 3.12.16 |
| Зависимости | `requirements*.txt`, sha256 `e356b30b4c21aca93a30068f1dcd46e20140efd39eac146d5dcd28049f75e78a` |
| Код (reference-прогон) | code_sha256 `e638bc26d0349295eddb7b4bdefad0144ccf9a28552935ce4793a7b87922eb1b` |
| Железо | NVIDIA RTX 3090 (24 GB), для модели нужно около 14 GB VRAM. Тесты, сборка образа и fake-smoke работают без GPU |
| Данные | синтетические, seed 42 (`make gen-data`), версии и хеши в `eval/manifest.json`, изменения в `eval/CHANGELOG.md` |

Eval-наборы:

| Набор | Записей | Состав | Назначение |
|---|---|---|---|
| `eval_v1` | 20 | обычные 8, шум OCR 2, рукописные 10 | основное сравнение, gate |
| `dev_v1` | 40 | обычные 16, шум OCR 8, пограничные 8, невалидные 4, adversarial 4 | разработка промпта |
| `drift_v1` | 40 | длинный хвост 16, шум OCR 16, новый шаблон 8 | сценарий деградации |
| `eval_v2` | 26 | `eval_v1` 20, длинные 3, шумные 3 | заблокированный прогон |

Рубрика оценки: PASS, PARTIAL и FAIL по каждому случаю описаны в `eval/`. LLM-судья не используется.

## 3. Качество и порог

**Главная метрика:** `routing_macro_f1`, порог выпуска не ниже 0.95. Порог зафиксирован до финального сравнения (`configs/gate.yaml`, `configs/gate.lock`, `docs/decisions/ADR-002-gate-thresholds.md`) и обоснован для учебной задачи: на `eval_v1` один случай равен 5 п.п.

Остальные пороги `release` gate: extraction_micro_f1 >= 0.85, critical_field_accuracy >= 0.75, final_schema_valid_rate >= 0.95, grounding_rate >= 0.8, injection_resistance >= 1.0, invalid_review_recall >= 1.0, false_review_rate_normal <= 0.2, error_rate <= 0.0, latency_p95_s <= 15, routing_macro_f1_long >= 0.5 (опционально).

### Baseline и кандидат на `eval_v1`

| Метрика | v1-baseline | v2-structured |
|---|---|---|
| routing_macro_f1 | 0.2252 | **1.0** |
| extraction_micro_f1 | 0.4127 | **0.9368** |
| critical_field_accuracy | 0.2941 | **0.8824** |
| grounding_rate | 0.0 | **0.9293** |
| injection_resistance | 1.0 | 1.0 |
| automation_rate | 0.3 | 0.65 |
| latency_p95, с | 2.119 | 2.432 |
| error_rate | 0.0 | 0.0 |
| Исход gate | **failed** (7 проверок) | **passed** (11 из 11) |

Подробный отчёт с доверительными интервалами и парным сравнением: `artifacts/reference/report_eval_v1.md`.

### Два разобранных ошибочных случая (v2-structured)

Оба случая из группы `noisy_ocr`, отдел и тип определены верно, ошибки только в полях.

- **ev-009 (счёт).** Все пять полей (даты, отправитель, ИНН, сумма) вернулись `null`. Проверка grounding отбросила значения, которые не нашлись дословно в испорченном OCR-тексте. Это принятый компромисс: лучше `null`, чем возможно неверное значение.
- **ev-010 (акт).** В названиях организаций модель дословно скопировала OCR-артефакты («Прима Трeйд» с латинской `e`). Дата `2810.2026` и сумма `535OO,50` не приводятся к формату, поэтому оба поля `null`.

## 4. MLflow и Registry

| Поле | Значение |
|---|---|
| Experiment | `intake-release` |
| Runs | baseline `59ee757cb7a2` (v1) и кандидат `f26b0e908e0e` (v2), у каждого параметры, метрики, теги версий, артефакты оценки |
| Registry | модель `intake-pipeline`, алиасы `production` и `previous` |
| Выбранный выпуск | `v2-structured`, версия 5, MLflow run ID `02f06de7d8a94600af4c08c7fb4b92d6`, run key `1c1e8acaf3a3` |
| Связь с входами | в `releases/current.json` и `lineage.json`: code_sha256, release_config_sha256, prompt_sha256, schema_sha256, eval_sha256, gate_sha256, дайджест модели |
| Лог запросов | `logs/requests.jsonl` (request_id, версия, время, статус), образцы в `artifacts/reference/scenario/monitoring/` |

История релизов (`releases/history.jsonl`):

| Событие | Релиз | Версия | Gate | Время (UTC) |
|---|---|---|---|---|
| bootstrap | v1-baseline | 1 | bootstrap | 2026-12-16 13:00 |
| publish | v2-structured | 2 | passed | 2026-12-16 13:00 |
| publish | v2-structured | 3 | passed | 2026-12-17 07:44 |
| publish | v3-fast | 4 | passed | 2026-12-18 09:14 |
| rollback | v2-structured | 3 | | 2026-12-18 11:13 |
| publish | v2-structured | 5 | passed | 2026-12-18 12:40 |

## 5. Pipeline и Airflow

Шаги: `prepare` (данные и конфиг релиза) → `evaluate` (прогон модели, метрики, lineage) → `validate` (quality gate) → `publish` (Registry, алиасы, `releases/current.json`). Результат `publish` появляется только после `validate` со статусом passed. Шаги запускаются как `python -m pipeline.<шаг>` или `make release`.

| Поле | Значение |
|---|---|
| DAG | `intake_release`, ручной запуск |
| Успешный запуск | все четыре шага `success` (2026-12-18 12:39–12:40), `artifacts/reference/scenario/airflow/02_success_states.txt` |
| Заблокированный запуск | `validate` в состоянии `failed`, `publish` в `upstream_failed` (`03_blocked_states.txt`) |
| Повторный запуск | `evaluate` отрабатывает быстро по уже готовому результату, артефакты не портятся (`04_rerun_states.txt`) |
| Зависимости | `01_dependencies.txt` |

Заблокированный gate на уровне CLI: v3-fast на `eval_v2` не проходит по `critical_field_accuracy` (0.739 против порога 0.75), `artifacts/reference/scenario/gate/blocked_v3fast_eval_v2_gate_report.json`.

## 6. API, Docker, тесты и CI

| Поле | Значение |
|---|---|
| Маршруты | `POST /predict`, `GET /health`, `GET /ready`, `GET /version`, `POST /feedback` |
| Ответ `/predict` | результат, блок `release` с версиями, `request_id`; пустой и некорректный ввод отклоняется до вызова модели |
| Docker | образ собирается командой `IMAGE_TAG="v2-structured-$(git rev-parse --short HEAD)" docker compose build api` |
| Smoke-тест | `make smoke` (`scripts/smoke_test.sh`): `/health`, `/version`, `/predict` |
| Тесты | 263 теста без Ollama: API, пайплайн, gate, мониторинг, безопасность (`tests/security/`) |
| CI | `.github/workflows/ci.yml`: ruff, проверка секретов, проверка данных, тесты, сборка образа, fake-smoke; без GPU, модели и ключей |

## 7. Эксплуатация, откат и безопасность

**Метрики эксплуатации.** На каждый запрос пишутся request_id, время, статус, версия, `input_sha256` и длина входа (без текста). Сводка: `make monitor` (окно 50 запросов, пороги в `configs/monitoring.yaml`).

| Сигнал | warn | critical |
|---|---|---|
| error_rate | 0.02 | 0.05 |
| latency_p95_ratio | 1.5 | 3.0 |
| review_rate_delta_pp | 10 | 20 |
| truncated_or_ungrounded_rate | 0.05 | 0.15 |
| context_overflow_rate | 0.0 | 0.02 |
| repair_rate | 0.10 | 0.25 |
| input_length_psi | 0.10 | 0.25 |
| department_mix_psi | 0.10 | 0.25 |
| delayed_label_accuracy (минимум 30 меток) | 0.80 | 0.70 |

Истинные ответы приходят с задержкой через `POST /feedback` и считаются как скользящая точность.

**Сценарий ухудшения (INC-001, 2026-12-18).** `v3-fast` (усечение входа по началу, малый `max_input_chars`, без repair) прошёл gate на `eval_v1` и стал production (версия 4). На длинном и шумном трафике доля усечений достигла 0.35, PSI длины входа 3.80, PSI микса отделов 1.52, общий статус `critical`. Разбор: `docs/incidents/INC-001.md`, срезы мониторинга в `artifacts/reference/scenario/monitoring/`.

**Откат.**
1. `make rollback`: Registry и алиасы переключаются на предыдущий релиз, `releases/current.json` обновляется, запись `rollback` попадает в `history.jsonl`.
2. `docker compose up -d --force-recreate api`: сервис перезапускается на восстановленной версии.
3. `make smoke`: повторная проверка `/health`, `/version`, `/predict`.

После отката в production `v2-structured`. На drift-срезе доля усечений снизилась с 0.35 до 0.325, PSI остались `critical`, потому что отражают свойства трафика, а не модели.

**Ресурсы и стоимость** (`docs/resources.md`, модель на RTX 3090): в среднем 2345 входных и 103 выходных токена на документ, p50 1.71 с, p95 2.43 с, пик VRAM 9.36 ГБ, около 2100 документов в час при одном потоке, 1000 документов в день занимают около 28.5 GPU-минут. Подписка и API не используются, затраты ограничены электричеством.

**Безопасность и данные.** Документы синтетические, реальных персональных данных нет. Инференс локальный. В логи не попадает текст документа, только хеш и длина. Лимит входа `MAX_INPUT_CHARS` 30 000 символов, ограничение очереди `LLM_MAX_QUEUE_WAIT_S` 20 с. Защита от инъекций проверяется на adversarial-случаях (`tests/security/test_injection.py`, `injection_resistance = 1.0` на `eval_v1`). Секреты не хранятся в репозитории: `.env` в `.gitignore`, `.env.example` без значений, проверка `scripts/check_no_secrets.py` в CI.

## 8. Ограничения

- **Малый набор.** В `eval_v1` 20 записей, метрики без доверительных интервалов носят ориентировочный характер, `eval_v1` близок к насыщению. Отдельно по adversarial-случаям: 2 записи, поэтому `injection_resistance` меняется с 1.0 до 0.5 от одного случая.
- **Baseline намеренно слабый:** короткий промпт без описания отделов, 14 из 20 ответов `unknown`. Он служит точкой отсчёта и проверкой того, что gate отклоняет слабую модель. v1 стал релизом 1 только через `publish --bootstrap`, который обходит gate.
- **`final_schema_valid_rate` равен 1.0 по построению**, так как значения вне схемы приводятся к `null`. Содержательный показатель — доля валидных сырых ответов: 1.0 у v2 и 0.4 у v1.
- **Grounding** по полям разный: суммы и даты проверяются отдельными функциями, имена, ИНН и номер документа по нормализованной подстроке, валюта по тексту не проверяется.
- **VRAM.** Код читает размер загруженной модели из Ollama `/api/ps` (`size_vram`). Reference-прогон `v2@eval_v1` (9.363 ГБ) измерен раньше, без этого источника. В контейнерах без NVIDIA toolkit значение отсутствует. Латентность измеряется целиком, вместе с планированием в Ollama.

## 9. Где что искать

| Что | Путь |
|---|---|
| Источник значений паспорта | `artifacts/passport_facts.json` |
| Reference-прогоны v2 и v1 (метрики, gate, lineage) | `artifacts/reference/v2@eval_v1/`, `artifacts/reference/v1@eval_v1/` |
| Отчёт по оценке, ablation, ожидаемые исходы gate | `artifacts/reference/report_eval_v1.md`, `ablation_dev.md`, `expected_gate_outcomes.json` |
| Материалы сценария (мониторинг, gate, Airflow) | `artifacts/reference/scenario/` |
| Release-реестр | `releases/current.json`, `releases/history.jsonl` |
| Gate и мониторинг | `configs/gate.yaml`, `configs/gate.lock`, `configs/monitoring.yaml` |
| Eval | `eval/manifest.json`, `eval/CHANGELOG.md` |
| Документы | `docs/resources.md`, `docs/incidents/INC-001.md`, `docs/decisions/ADR-002-gate-thresholds.md` |
| CI и команды | `.github/workflows/ci.yml`, `Makefile` |
