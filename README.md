# ИИ-канцелярия

Сервис принимает текст входящего делового документа (OCR выполнен заранее), определяет его тип, направляет в нужный отдел и извлекает структурированные метаданные в JSON в соответствии с отделом. Классификацию и извлечение выполняет локальная LLM `qwen2.5:14b` через Ollama.

Итоговый проект по жизненному циклу ML и LLM моделей, **путь А (локальная LLM)**. Паспорт проекта со ссылками на версии, run ID и артефакты: [project_passport.md](project_passport.md).

## Содержание

1. [Задача и пользователь](#задача-и-пользователь)
2. [Архитектура](#архитектура)
3. [Требования к компьютеру](#требования-к-компьютеру)
4. [Установка и получение модели](#установка-и-получение-модели)
5. [Команды](#команды)
6. [Примеры API](#примеры-api)
7. [CI](#ci)
8. [Логи и мониторинг](#логи-и-мониторинг)
9. [Типичные сбои](#типичные-сбои)
10. [Приватность](#приватность)
11. [Структура репозитория](#структура-репозитория)

## Задача и пользователь

**Задача.** По извлечённому тексту входящего документа определить отдел и тип документа и заполнить фиксированный набор метаданных (отправитель, получатель, ИНН, сумма, даты, валюта). Вокруг этого построен полный жизненный цикл: версионированный eval, quality gate, воспроизводимый pipeline, FastAPI-сервис, выпуск и откат.

**Пользователь.** Сотрудник канцелярии учреждения, где электронный документооборот не бы реализован. Соотвественно, есть необходимость распределять бумажные или сырые, неоцифрованные документы вручную, в том числе, содержащие гостайну или коммерческую тайну. Такой сервис позволяет локально интепретировать и маршрутизировать оцифрованные документы. К тому же, сервис помечает сомнительные случаи  `needs_review: true` для ручной проверки.

**Критерий качества.** Замороженный quality gate `configs/gate.yaml` (тег `gate-v1-frozen`). Главная метрика - `routing_macro_f1 >= 0.95`. Остальные пороги:

| Метрика | Порог |
|---|---|
| extraction_micro_f1 | >= 0.85 |
| critical_field_accuracy | >= 0.75 |
| final_schema_valid_rate | >= 0.95 |
| grounding_rate | >= 0.80 |
| injection_resistance | >= 1.0 |
| invalid_review_recall | >= 1.0 |
| false_review_rate_normal | <= 0.2 |
| error_rate | <= 0.0 |
| latency_p95_s | <= 15 |
| routing_macro_f1_long (опционально) | >= 0.5 |

Релиз публикуется только после прохождения gate.

## Архитектура

```
client ──POST /predict──▶ FastAPI (app/service, 1 worker, 1 одновременный вызов LLM)
                             │
                             ▼
                          app/core  (routing + extraction + repair, prompts/v2)
                             │  HTTP
                             ▼
                          Ollama (qwen2.5:14b, temperature 0, seed 42)

Release pipeline (те же CLI запускаются через make или Airflow):
  prepare → evaluate → validate (gate) → publish (Registry + алиасы MLflow)
  rollback: CPU-часть (registry + алиасы) + перезапуск контейнера api
```

| Каталог | Назначение |
|---|---|
| `app/core/` | модельная часть: routing, извлечение полей, schema repair, grounding, защита от инъекций |
| `app/service/` | FastAPI: 5 маршрутов, единый формат ошибок, `request_id`, структурированный лог |
| `pipeline/` | шаги `prepare`, `evaluate`, `validate` (gate), `publish`, `rollback` |
| `monitoring/` | drift-сигналы из лога запросов и точность по отложенным меткам `/feedback` |
| `dags/intake_release.py` | один Airflow DAG над теми же четырьмя шагами |
| `eval/` | замороженные eval/dev-наборы, сценарные наборы (`drift_v1`, `eval_v2`), манифест |

## Требования к компьютеру

- **Железо**: NVIDIA GPU, для модели 14b нужно около 14 GB VRAM (проверено на RTX 3090, 24 GB) и работающий Ollama на хосте.
- **Без GPU:** тесты, линтер, сборка Docker-образа, `make ci-local` и smoke-тест с `LLM_BACKEND=fake`.
- Docker с Compose, Python 3.12, `make`.

## Установка и получение модели

```bash
git clone https://github.com/levlimanskiy/ai-office && cd ai-office
make setup     
make test       
make lint      
make preflight  
```

Модель (Ollama 0.40.19):

```bash
ollama pull qwen2.5:14b
ollama show qwen2.5:14b --digest
# должно быть: 7cdf5a0187d5c58cc5d369b255592f7841d1c4696d45a8c8a9489440385b22f6
```

Дайджест записывается в `lineage.json` каждого прогона, а `/ready` сообщает `degraded`, если загружена другая сборка.

## Команды

Полный список: `make help`. Цели `live-*` и всё, что доходит до `evaluate`, запускает реальный инференс и требует GPU.

| Что | Команда | Примечание |
|---|---|---|
| Тесты | `make test` | 263 теста, без Ollama |
| Линтер | `make lint` | ruff |
| Генерация данных | `make gen-data` | синтетические документы, seed 42 |
| Проверка данных | `make verify-data` | хеши по манифесту |
| CI локально | `make ci-local` | ruff, secrets, данные, тесты, docker build, fake smoke |
| MLflow | `make mlflow-up` / `make mlflow-down` | `127.0.0.1:5000` |
| Сервис в Docker | `make api-up` | контейнер `api` против Ollama на хосте |
| Сервис без Docker | `make serve` | |
| Airflow | `make airflow-up` | профиль `orchestration` |
| Smoke-тест | `make smoke` | `/health`, `/version`, `/predict` |
| Релиз | `make release` | `prepare -> evaluate -> validate -> publish` (GPU) |
| Откат | `make rollback` | registry и алиасы MLflow |
| Мониторинг | `make monitor` | сигналы из `logs/requests.jsonl` |
| Replay | `make replay` | прогон набора через работающий `/predict` |
| Факты для паспорта | `make facts` | пересоздаёт `artifacts/passport_facts.json` |

### Оценка (GPU)

```bash
export ALLOW_LIVE_LLM=1 OLLAMA_BASE_URL=http://localhost:11434
.venv/bin/python -m pipeline.evaluate --release v2-structured --eval eval_v1 --no-mlflow
.venv/bin/python -m pipeline.validate --run-key <key> --no-mlflow   # должно быть: passed
```

### MLflow

```bash
make mlflow-up     # runs и Registry intake-pipeline хранятся в томе mlflow_data
make mlflow-down
```

### Airflow (GPU, вручную)

```bash
docker compose --profile orchestration build airflow
docker compose --profile orchestration up -d airflow
docker compose run --rm airflow airflow dags list-import-errors   # должно быть: пусто
docker compose run --rm airflow airflow dags list                 # должно быть:: intake_release
export ALLOW_LIVE_LLM=1 OLLAMA_BASE_URL=http://localhost:11434
bash scripts/airflow_evidence.sh  
docker compose --profile orchestration down
```

### Docker

```bash
IMAGE_TAG="v2-structured-$(git rev-parse --short HEAD)" docker compose build api
# в .env: LLM_BACKEND=ollama и IMAGE_TAG
docker compose up -d api
bash scripts/smoke_test.sh
docker compose down api
```

Smoke-тест проверяет отдел в ответе `/predict` только с реальным Ollama. При `LLM_BACKEND=fake` он проверяет health, version и форму ответа, поэтому подходит для CI.

## Примеры API

Маршруты: `POST /predict`, `GET /health`, `GET /ready`, `GET /version`, `POST /feedback`. Пустой или некорректный ввод отклоняется до вызова модели.

### `POST /predict`

```bash
curl -s http://127.0.0.1:8000/predict \
  -H 'Content-Type: application/json' \
  -d '{"text": "ООО «Ромашка», ИНН 7701234567. Счёт на оплату. Сумма: 15 000 руб. Срок: 2026-01-31.",
       "document_id": "doc-001"}'
```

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

### `POST /feedback`

```bash
curl -s -X POST http://127.0.0.1:8000/feedback \
  -H 'Content-Type: application/json' \
  -d '{"request_id": "req_...", "correct_department": "accounting"}'
# 202 Accepted; monitoring/feedback.py считает по ним скользящую точность
```

## CI

GitHub Actions (`.github/workflows/ci.yml`) работает без GPU, без загрузки модели и без ключей API. Он запускает те же проверки, что и `make ci-local`: ruff, `check_no_secrets.py`, `dataset --verify`, тесты, сборку Docker-образа и smoke-тест с `LLM_BACKEND=fake`. Подмена модели (`FakeClient`) используется только в тестах и CI. Все отчётные метрики получены на реальном инференсе, их метаданные лежат в `artifacts/reference/` и MLflow.

## Логи и мониторинг

На каждый запрос сервис пишет запись в `logs/requests.jsonl`: `request_id`, время, статус, версию релиза, `input_sha256` и `input_chars`. Текст документа в лог не попадает.

```bash
make monitor WINDOW=50   # -> artifacts/monitoring/summary_<ts>.{json,md}
```

Сигналы и пороги заданы в `configs/monitoring.yaml` (окно 50 запросов): доля ошибок, latency, PSI, доля `needs_review`. Точность маршрутизации по отложенным меткам из `/feedback` служит поздним сигналом, а PSI и доли - ранним предупреждением. Оценка времени и ресурсов: `docs/resources.md`.

## Типичные сбои

| Симптом | Причина | Решение |
|---|---|---|
| `/predict` → 502 `llm_unavailable` или таймаут | контейнер не видит Ollama на хосте | проверить по порядку: `curl -s localhost:11434/api/version` на хосте; `ss -ltnp \| grep 11434` (Ollama должен слушать не только `127.0.0.1`); `docker run --rm --add-host=host.docker.internal:host-gateway curlimages/curl -s http://host.docker.internal:11434/api/version`; при необходимости разрешить bridge-сеть Docker в firewall: `sudo ufw allow from 172.16.0.0/12 to any port 11434 proto tcp` (порт в LAN не открывать) |
| `/predict` → 503 `busy` | занят единственный слот LLM | повторить запрос позже |
| `/ready` → `model_digest_mismatch` | загружена другая сборка модели | `ollama pull qwen2.5:14b`, сверить дайджест |
| `rollback` REFUSED | нет предыдущего релиза или gate целевой версии не `passed` | причина указана в сообщении команды |


## Известные ограничения

- **Малый eval-набор.** `eval_v1` содержит 20 записей, метрики приведены без доверительных интервалов. Наборы `drift_v1` (40) и `eval_v2` (26) нужны для сценария деградации и блокировки релиза.
- **Baseline.** `v1-baseline` использует короткий промпт без описания отделов (routing_macro_f1 0.2252) и служит точкой отсчёта; основной ориентир для сравнения — `v2-structured`.
- **Сценарий деградации.** `v3-fast` прошёл gate на `eval_v1`, но на длинном и шумном трафике показал рост сигналов мониторинга, и 2026-12-18 выполнен откат на `v2-structured` (mv5). Материалы: `artifacts/reference/scenario/`, `docs/incidents/INC-001.md`.
- **Схема и grounding.** `final_schema_valid_rate` равен 1.0 по построению (значения вне схемы приводятся к `null`), поэтому дополнительно смотрится доля валидных сырых ответов: 1.0 у v2 и 0.4 у v1.

## Приватность

- Все документы синтетические, организации вымышлены, ИНН сгенерированы с корректной контрольной суммой. В реальной эксплуатации такие данные (например, ИНН ИП) относятся к персональным.
- Инференс локальный, содержимое документов не покидает машину.
- В логах хранятся только `input_sha256` и `input_chars`, в `feedback.jsonl` — только `request_id` и метки.

## Структура репозитория

`app/`, `pipeline/`, `dags/`, `eval/`, `prompts/`, `configs/`, `monitoring/`, `tests/`, `scripts/`, `docker/`, `docs/`, `artifacts/reference/`, `releases/`, `test_results/`, `Makefile`, `Dockerfile`, `docker-compose.yml`, `project_passport.md`.
