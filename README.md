# LLM Document Intake Service

> Итоговый проект по MLOps — прогнать небольшую модельную систему через полный
> жизненный цикл (**вариант A: локальная LLM на Ollama**).
> **Статус: завершён.** Каждое число ниже скопировано из
> `artifacts/passport_facts.json` (генерируется `scripts/collect_facts.py` из
> закоммиченных reference-артефактов) — ничего не выдумано.

## Что делает (задача и пользователь)

**Задача.** Взять извлечённый текст входящего делового документа, маршрутизировать
его в нужный отдел и извлечь фиксированный набор метаданных (отправитель,
получатель, ИНН, сумма, даты, валюта) — с quality gate, версионированием,
воспроизводимым пайплайном, FastAPI-сервисом и задокументированным путём отката.

**Пользователь.** Back-office / канцелярский персонал, принимающий входящие
деловые документы (счета, договоры, HR-письма, IT-тикеты) и обязаный разложить их
по отделам. Сервис предварительно маршрутизирует и заполняет поля; человек
проверяет низконадёжные кейсы (`needs_review: true`).

**Измеримый критерий.** Замороженный `release` gate (`configs/gate.yaml`, тег
`gate-v1-frozen`): routing_macro_f1 >= 0.95 [основная]; extraction_micro_f1 >= 0.85;
critical_field_accuracy >= 0.75; final_schema_valid_rate >= 0.95; grounding_rate >=
0.8; injection_resistance >= 1.0; invalid_review_recall >= 1.0; false_review_rate_normal
<= 0.2; error_rate <= 0.0; latency_p95_s <= 15; routing_macro_f1_long >= 0.5 (опционально).
Релиз публикуется только если проходит.

## Вариант A — локальная LLM на Ollama

Без cloud API, без API-ключа. Модель работает на локальном Ollama-сервере; сервис и
пайплайн обращаются к нему по HTTP. Это держит весь контент документов на хосте
(см. *Приватность* ниже) и делает всю систему воспроизводимой на одной машине.

## Architecture

```
                        ┌─────────────────────────────────────────────┐
                        │                FastAPI service              │
  client ──/predict──▶  │  app/service/main.py  (5 routes, 1 worker)  │
                        │  asyncio.Semaphore(1) → at most 1 LLM call  │
                        └───────────────┬─────────────────────────────┘
                                        │  pipeline.run(text)
                                        ▼
                        ┌─────────────────────────────────────────────┐
                        │   app/core/  (routing + extraction + repair)│
                        │   prompts/v2/*  (flat decoder schemas)      │
                        └───────────────┬─────────────────────────────┘
                                        │  Ollama HTTP (localhost:11434)
                                        ▼
                        ┌─────────────────────────────────────────────┐
                        │   Ollama  (qwen2.5:14b, temp 0, seed 42)    │
                        └─────────────────────────────────────────────┘

  Release pipeline (same CLIs, driven by make or Airflow):
    prepare → evaluate → validate (gate) → publish (registry + MLflow aliases)
    rollback (CPU half) + docker compose up -d --force-recreate api (live half)
```

- **`app/core/`** — модельная система: routing (department + doc_type), извлечение
  полей, schema repair, grounding-проверка, устойчивость к injection.
- **`app/service/`** — FastAPI-сервис (5 маршрутов, JSON-контракт ошибок,
  request_id-мидлвар, single-flight LLM-слот, структурированный лог в
  `logs/requests.jsonl`).
- **`pipeline/`** — release-харнес: `prepare`, `evaluate`, `validate` (gate),
  `publish`, `rollback`, `releases` (registry).
- **`monitoring/`** — drift-сигналы из request-лога + routing-точность с
  отложенными метками из `/feedback`.
- **`dags/intake_release.py`** — один Airflow DAG, управляющий теми же четырьмя CLI.
- **`eval/`** — замороженные eval/dev-наборы + сценарные наборы (drift_v1, eval_v2)
  + манифест.

## Требования к железу

- **GPU:** NVIDIA RTX 3090 (24 GB VRAM). Модели 14b нужно ~14 GB VRAM для загрузки.
- **CPU-only шаги** (тесты, Docker build, fake-backend smoke, `make ci-local`)
  выполняются без GPU.
- **VRAM-эксклюзивность:** live-инференс выполняется человеком вручную (нужен
  доступ к GPU); автоматизированные шаги live LLM/Ollama/inference не запускают.

## Установка

```bash
git clone <repo> && cd ML_LLM
make setup      # создать Python 3.12 venv + установить dev-зависимости
make test       # прогнать (mocked) тесты — CPU-only, без Ollama
make lint       # ruff
make preflight  # проверки хоста
```

## Получение модели

```bash
ollama pull qwen2.5:14b
# проверить, что дайджест совпадает с записанным в lineage.json каждого прогона:
ollama show qwen2.5:14b --digest
#   ожидаемо: 7cdf5a0187d5c58cc5d369b255592f7841d1c4696d45a8c8a9489440385b22f6
```

Использованная версия Ollama: **0.40.19**. Дайджест записан в `lineage.json`
каждого прогона и проверяется эндпоинтом сервиса `/ready` (несовпадение → `degraded`).

## Команды

Все цели — в `Makefile` (`make help` их перечисляет). Цели `live-*` и любой шаг,
доходящий до `evaluate`, выполняются **вручную** (запускают реальный инференс).

| Что | Команда | Примечание |
|---|---|---|
| Тесты | `make test` | CPU-only, FakeClient, без Ollama |
| Lint | `make lint` | ruff |
| Генерация данных | `make gen-data` | синтетические документы (seed 42) |
| Проверка данных | `make verify-data` | `dataset --verify` (хеши манифеста) |
| CI (локально) | `make ci-local` | чистый venv: ruff + secrets + dataset + тесты + docker build + fake smoke |
| MLflow up/down | `make mlflow-up` / `make mlflow-down` | tracking-сервер на `127.0.0.1:5000` |
| Сервис up | `make api-up` | Docker `api` против host Ollama |
| Airflow up | `make airflow-up` | `--profile orchestration` (mlflow + airflow) |
| Smoke-тест | `make smoke` | `/health`, `/version`, golden `/predict` |
| Release | `make release` | `prepare → evaluate → validate → publish` (LIVE) |
| Rollback | `make rollback` | CPU-часть (registry + MLflow-алиасы) |
| Serve | `make serve` | запуск сервиса напрямую (не Docker) |
| Мониторинг | `make monitor` | drift-сигналы из `logs/requests.jsonl` |
| Replay | `make replay` | replay набора против работающего `/predict` |
| Facts | `make facts` | пересоздать `artifacts/passport_facts.json` |

### Оценка релиза (LIVE — вручную)

```bash
export ALLOW_LIVE_LLM=1 OLLAMA_BASE_URL=http://localhost:11434
.venv/bin/python -m pipeline.evaluate --release v2-structured --eval eval_v1 --no-mlflow
.venv/bin/python -m pipeline.validate --run-key <key> --no-mlflow   # ожидаемо: passed
```

### Запуск тестов (CPU-only)

```bash
make test          # 263 теста, все mocked (FakeClient)
```

### MLflow

```bash
make mlflow-up     # tracking-сервер на 127.0.0.1:5000
# прогоны + registry intake-pipeline сохраняются в томе mlflow_data
make mlflow-down
```

### Airflow (LIVE-демо — вручную)

```bash
docker compose --profile orchestration build airflow
docker compose --profile orchestration up -d airflow
# sanity (CPU-only, без инференса)
docker compose run --rm airflow airflow dags list-import-errors   # ожидаемо: пусто
docker compose run --rm airflow airflow dags list                 # ожидаемо: intake_release
# четыре демо (LIVE)
export ALLOW_LIVE_LLM=1 OLLAMA_BASE_URL=http://localhost:11434
bash scripts/airflow_evidence.sh
docker compose --profile orchestration down
```

### Docker (сервис)

```bash
# сборка (CPU-only; без инференса)
IMAGE_TAG="v2-structured-$(git rev-parse --short HEAD)" docker compose build api

# запуск с реальным бэкендом (нужен GPU — вручную)
# в .env должны быть LLM_BACKEND=ollama и IMAGE_TAG
docker compose up -d api
bash scripts/smoke_test.sh        # /health, /version, golden /predict
docker compose down api
```

`scripts/smoke_test.sh` проверяет golden-отдел `/predict` только когда сервис работает
с реальным Ollama-бэкендом; при `LLM_BACKEND=fake` проверяет health + version +
форму ответа (CPU-only, безопасно для CI).

## Примеры API

Пять маршрутов: `/predict`, `/health`, `/ready`, `/version`, `/feedback`.

### `POST /predict`

```bash
curl -s http://127.0.0.1:8000/predict \
  -H 'Content-Type: application/json' \
  -d '{
    "text": "ООО «Ромашка», ИНН 7701234567. Счёт на оплату. Сумма: 15 000 руб. Срок: 2026-01-31.",
    "document_id": "doc-001"
  }'
```

Ответ:

```json
{
  "request_id": "req_...",
  "release": {"release_id": "v2-structured", "model_version": "5",
               "prompt_version": "v2", "schema_version": "v2"},
  "doc_type": "invoice",
  "department": "accounting",
  "metadata": {"sender_name": "ООО «Ромашка»", "sender_inn": "7701234567",
                "total_amount": "15000", "currency": "RUB", "deadline_date": "2026-01-31"},
  "needs_review": false,
  "review_reasons": []
}
```

### `GET /version`

```bash
curl -s http://127.0.0.1:8000/version
# {"release_id": "v2-structured", "model_version": "5", "run_key": "1c1e8acaf3a3",
#  "model_name": "qwen2.5:14b", "model_digest": "7cdf5a...", "llm_backend": "ollama", ...}
```

### `POST /feedback` (отложенный ground truth)

```bash
curl -s -X POST http://127.0.0.1:8000/feedback \
  -H 'Content-Type: application/json' \
  -d '{"request_id": "req_...", "correct_department": "accounting"}'
# 202 Accepted — склеивается monitoring/feedback.py в rolling accuracy
```

## CI

GitHub Actions (`.github/workflows/ci.yml`) — **без GPU, без загрузки модели, без API-ключа**.
Выполняет те же проверки, что `make ci-local`: ruff, `check_no_secrets.py`,
`dataset --verify`, полный набор тестов, Docker build и `LLM_BACKEND=fake`
smoke. `FakeClient` используется **только** в тестах/CI; все отчитываемые
качественные числа приходят из реального Ollama-инференса (см. `artifacts/reference/`
и MLflow).

## Просмотр логов

Сервис пишет структурированную allowlist-запись на каждый запрос в
`logs/requests.jsonl` (без сырого текста документа — только `input_sha256` +
`input_chars`). Просматривайте отчётом мониторинга:

```bash
make monitor WINDOW=50     # drift-сигналы (error rate, latency, PSI, review rate, ...)
# → artifacts/monitoring/summary_<ts>.{json,md}
```

Сигналы и пороги: `configs/monitoring.yaml` (скользящее окно = 50 запросов).
Routing-точность с отложенными метками (из `/feedback`) — слой поздно приходящего
ground truth; PSI/rate-сигналы — слой раннего предупреждения.

## Устранение неполадок

### Контейнер → host Ollama (часть, которая обычно ломается)

Сервис `api` доходит до Ollama на хосте через
`extra_hosts: ["host.docker.internal:host-gateway"]` и
`OLLAMA_BASE_URL=http://host.docker.internal:11434`. Если `/predict` таймаутится или
возвращает 502/503, пройдите лестницу по порядку и остановитесь на первой
неудачной ступеньке:

| # | Проверка | Команда |
|---|---|---|
| 1 | host Ollama доступен | `curl -s localhost:11434/api/version` |
| 2 | wildcard bind (не `127.0.0.1`) | `ss -ltnp \| grep 11434` |
| 3 | путь контейнер → хост | `docker run --rm --add-host=host.docker.internal:host-gateway curlimages/curl -s http://host.docker.internal:11434/api/version` |
| 4 | firewall: разрешить Docker bridge-диапазон до 11434 (не **открывать** 11434 в LAN) | `sudo ufw allow from 172.16.0.0/12 to any port 11434 proto tcp` |
| 5 | кастомный `host-gateway-ip` / rootless Docker используют другой host-адрес — выставить `OLLAMA_BASE_URL` соответственно | `systemctl cat ollama`, `/etc/docker/daemon.json` |
| 6 | fallback: `network_mode: host` для `api`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`, убрать маппинг `ports:` | (только Linux; fallback, не дефолт) |

### Прочее

| Симптом | Вероятная причина | Решение |
|---|---|---|
| `/predict` → 503 `busy` | single-flight LLM-слот насыщен | подождать и повторить (сервис работает как спроектировано); или снизить частоту запросов |
| `/predict` → 502 `llm_unavailable` | Ollama недоступен из контейнера | пройти лестницу выше |
| `/ready` → `model_digest_mismatch` | загружена другая сборка модели | `ollama pull qwen2.5:14b` снова; проверить дайджест |
| `rollback` REFUSED | нет предыдущего релиза / нет run-каталога / gate цели не `passed` | прочитать причину — CPU-часть детерминированная и точно говорит, какая проверка не прошла |
| `validate` PASSES неожиданно | кандидат сильнее, чем предполагает сконструированный сценарий | отчитать реальные числа — не форсировать провал |

## Ограничения (честная подача)

- **Малый N.** Основной eval-набор (`eval_v1`) — **20 записей** (8 нормальных,
  2 noisy OCR, 10 рукописных). Метрики — точечные оценки **без доверительных
  интервалов**; относитесь к ним как к ориентировочным, а не статистически
  устойчивым. Наборы drift/eval_v2 (40 / 26 записей) — сценарные наборы для демо
  мониторинга и заблокированного прогона, а не больший holdout.
- **`v1-baseline` — соломенное зерно.** `v1-baseline` (routing_macro_f1 **0.2252**,
  first_pass **0.4**) — намеренно минимальный 2-строчный промпт **без определений
  отделов**; предсказывает `unknown` на 14/20 записях. Существует только как
  bootstrap-зерно (релиз #1 через `publish --bootstrap`), чтобы доказать, что gate
  **отклоняет** слабую модель — это не честный «слабый, но реальный» baseline.
  `v2-structured` — реальный baseline для сравнения.
- **Сконструированный сценарий (теперь полностью выполнен).** История «v3-fast
  проходит gate, затем деградирует» **реальна и была выполнена live** (2026-12-18):
  после переработки `v3-fast` (усечение только по head, малый `max_input_chars`,
  `repair 0`) **прошёл** release gate на `eval_v1` и был опубликован как production.
  Затем он подвергся длинному/шумному drift-трафику, сигналы мониторинга поднялись,
  и **откат** на `v2-structured` был выполнен. **`v2-structured` (mv5) — текущий
  production-релиз; `v3-fast` (mv4) — предыдущий релиз** (помечен `rolled_back`).
  Демо успеха ре-опубликовало `v2-structured` (mv5) на `eval_v1`. Восстановление
  маргинальное: `v2-structured` чуть лучше на drift-срезе (truncation 0.325 vs 0.35),
  но оба остаются `critical` по PSI-сигналам (свойства трафика, а не модели).
  Закоммиченные доказательства — под `artifacts/reference/scenario/` (incident/recovered
  срезы, target validation и заблокированный gate-отчёт).
- **FakeClient** используется только в тестах/CI smoke. Все отчитываемые
  качественные числа приходят из реального Ollama-инференса; их метаданные хранятся
  в `artifacts/reference/` и MLflow.
- **VRAM отчитывается.** Финальный код читает footprint загруженной модели из Ollama
  `/api/ps` `size_vram`, с fallback на `nvidia-smi`; `vram_source` фиксирует, какой
  путь дал число. **Reference-прогон** (`v2@eval_v1`) отчитывает `vram_peak_gb` =
  9.363 GB с `vram_source` = null — это **более ранний bare-metal прогон** (измерен до
  перехода на `/api/ps`), а не чтение `/api/ps`. **Прогон `v3-fast`** отчитывает
  8.482 GB с `vram_source` = `ollama_api_ps` (финальный путь кода). Контейнерные
  прогоны (без NVIDIA toolkit) имеют `vram_peak_gb` = null. GPU-секунды не
  измеряются; латентность измеряется end-to-end (включая Ollama scheduling). См.
  `docs/resources.md` и `docs/provenance.md`.
- **`eval_v1` может быть слишком лёгким (насыщение).** v2 на уровне или около 1.0 по
  routing (1.0), doc_type (1.0), schema validity (1.0), injection resistance (1.0) и
  invalid-review recall (1.0). Ниже 1.0 только extraction (micro-F1 **0.937**),
  grounding (**0.929**) и critical-field accuracy (**0.882**). При 20 записях набор
  может быть **слишком лёгким, чтобы различить** хорошую и посредственную модель;
  настоящие зубы gate — sub-1.0 метрики extraction / grounding / critical-field и
  сценарные наборы `drift_v1` / `eval_v2`.
- **Schema validity: читать `first_pass`, а не `final`.** `final_schema_valid_rate`
  = 1.0 **по построению** — структурированный пайплайн приводит любое
  out-of-schema значение к `null`, поэтому финальный вывод всегда schema-валиден.
  Честный сигнал — `first_pass_schema_valid_rate` (как часто сырой вывод модели уже
  был валиден): v2 = **1.0**, v1 baseline = **0.4**. Мы показываем `first_pass`
  именно по этой причине. Gate по `first_pass` — *предложен, но ещё не применён*.
- **Grounding — полевой, а не равномерный.** Grounding проверяет, что извлечённое
  значение реально присутствует в исходном тексте, но проверка различается по полям:
  `total_amount` и две даты используют выделенные amount/date finders;
  `sender_inn`, `sender_name`, `recipient_name` и `document_number` используют
  нормализованное substring-совпадение; `currency` — enum и **не** grounding-уется
  по тексту. Значит, grounding — не равномерная гарантия «значение в тексте» по всем
  полям.

## Приватность

- **Нет реального PII:** все документы синтетические с вымышленными сущностями и
  сгенерированными checksum-валидными ИНН. В реальном использовании документы
  (напр. ИНН индивидуального предпринимателя) — персональные данные.
- **Локальный инференс** держит контент на хосте — ничего не покидает машину.
- **Логи** хранят только `input_sha256` + `input_chars` (без сырого текста);
  `feedback.jsonl` хранит только request id и метки.

## Структура

Ключевые точки входа: `Makefile`, `app/core/`, `app/service/`, `pipeline/`,
`monitoring/`, `dags/`, `eval/`, `configs/`, `artifacts/reference/`, `docs/`.
