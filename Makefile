# Makefile — единая точка входа для всех команд.
# Цели: setup, preflight, test, lint, gen-data, verify-data, ci-local,
# mlflow-up/down, api-up, airflow-up, smoke, replay, monitor, facts,
# release, rollback, serve и live-цели (live-probe, live-bakeoff,
# live-ablation, live-eval).

SHELL := /usr/bin/env bash
UV ?= $(shell command -v uv 2>/dev/null || echo "$(HOME)/.local/bin/uv")
PY := .venv/bin/python
RUFF := .venv/bin/ruff

.DEFAULT_GOAL := help

.PHONY: help
help:
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

.PHONY: setup
setup: ## Создать venv Python 3.12 и установить dev-зависимости
	$(UV) venv --python 3.12 .venv
	VIRTUAL_ENV=$$PWD/.venv $(UV) pip install -r requirements-dev.txt

.PHONY: preflight
preflight: ## Preflight-проверки хоста
	bash scripts/preflight.sh

.PHONY: test
test: ## Запустить тесты (все LLM-пути замocked)
	$(PY) -m pytest

.PHONY: lint
lint: ## Запустить ruff
	$(RUFF) check .

.PHONY: gen-data
gen-data: ## Пересоздать синтетические eval/dev-наборы + манифест (детерминированно, seed 42)
	$(PY) scripts/gen_synthetic_docs.py

.PHONY: verify-data
verify-data: ## Проверки целостности наборов (ids, enums, ИНН, grounding, хеши)
	$(PY) pipeline/dataset.py --verify

# Запуск CI-проверок локально. Те же команды, что в .github/workflows/ci.yml:
# чистый venv (ruff -> check_no_secrets -> dataset --verify -> pytest) плюс
# docker build с LLM_BACKEND=fake + smoke_test.sh. Без Ollama, без GPU, без API-ключей.
.PHONY: ci-local
ci-local: ## Запустить CI-проверки локально (чистый venv + docker build LLM_BACKEND=fake)
	@set -e; \
	TMP=$$(mktemp -d); trap 'rm -rf "$$TMP"' EXIT; \
	echo "  clean venv: $$TMP/venv"; \
	$(UV) venv --python 3.12 "$$TMP/venv"; \
	VIRTUAL_ENV="$$TMP/venv" $(UV) pip install -r requirements-dev.txt; \
	PY="$$TMP/venv/bin/python"; \
	echo "=== ruff ===";            "$$TMP/venv/bin/ruff" check .; \
	echo "=== check_no_secrets ==="; "$$PY" scripts/check_no_secrets.py; \
	echo "=== dataset --verify ==="; "$$PY" -m pipeline.dataset --verify; \
	echo "=== pytest ===";           "$$PY" -m pytest -q; \
	echo "=== docker-smoke ==="; \
	docker build -t intake-service:ci .; \
	docker run -d --name intake-smoke -p 8000:8000 \
	  -v "$$PWD/releases:/app/releases:ro" -e LLM_BACKEND=fake intake-service:ci; \
	for i in $$(seq 1 30); do curl -sf http://127.0.0.1:8000/health >/dev/null && break; sleep 2; done; \
	curl -sf http://127.0.0.1:8000/health >/dev/null; \
	BASE_URL=http://127.0.0.1:8000 bash scripts/smoke_test.sh; \
	docker rm -f intake-smoke || true; \
	echo "ci-local: PASS"

# --- live-цели (отказ, если не ALLOW_LIVE_LLM=1 + нет >=14 GB свободной VRAM) ---
define LIVE_GUARD
@if [ "$(ALLOW_LIVE_LLM)" != "1" ]; then \
  echo "refusing: live target needs ALLOW_LIVE_LLM=1 in the operator's shell"; \
  exit 1; \
fi
FREE_MB=$$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -1); \
if [ "$$FREE_MB" -lt 14336 ]; then \
  echo "refusing: need >= 14 GB free VRAM, have $$FREE_MB MB"; \
  exit 1; \
fi
endef

.PHONY: live-probe
live-probe: ## Пробоотбор schema-ключевых слов + чистый JSON + chars/token на кандидата (LIVE)
	$(LIVE_GUARD)
	$(PY) scripts/probe_ollama_schema.py

.PHONY: mlflow-up
mlflow-up: ## Запустить MLflow tracking-сервер (compose, 127.0.0.1:5000)
	docker compose up -d mlflow

.PHONY: mlflow-down
mlflow-down: ## Остановить MLflow tracking-сервер
	docker compose down mlflow

.PHONY: api-up
api-up: ## Запустить api-сервис (compose, 127.0.0.1:8000)
	docker compose up -d api

.PHONY: airflow-up
airflow-up: ## Запустить Airflow-оркестратор (compose, профиль orchestration)
	docker compose --profile orchestration up -d airflow

.PHONY: smoke
smoke: ## Обойти РАБОТАЮЩИЙ api-сервис: /health, /version, один /predict
	BASE_URL=http://127.0.0.1:8000 bash scripts/smoke_test.sh

# bake-off — baseline-пайплайн на dev_v1, по одному кандидату (эксклюзивность VRAM)
BAKEOFF_MODELS ?= qwen2.5:14b gemma4:12b qwen2.5:7b

.PHONY: live-bakeoff
live-bakeoff: ## Прогнать всех кандидатов на dev_v1 в intake-model-selection (LIVE)
	$(LIVE_GUARD)
	@for m in $(BAKEOFF_MODELS); do \
	  echo "=== bake-off: $$m ==="; \
	  $(PY) pipeline/evaluate.py --release v1-baseline --eval dev_v1 --model "$$m" \
	    --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" || exit 1; \
	done

# ablation-лестница — 5 ступеней, одна модель (qwen2.5:14b), dev_v1,
# эксперимент intake-v2-ablation. Порядок важен: L0 -> L4.
ABLATION_RUNGS ?= v1-baseline v2-abl-prompt v2-abl-schema v2-abl-normalize v2-structured

.PHONY: live-ablation
live-ablation: ## Прогнать ablation-лестницу из 5 ступеней на dev_v1 (LIVE)
	$(LIVE_GUARD)
	@for r in $(ABLATION_RUNGS); do \
	  echo "=== ablation: $$r ==="; \
	  $(PY) pipeline/evaluate.py --release "$$r" --eval dev_v1 \
	    --experiment intake-v2-ablation \
	    --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" || exit 1; \
	done

# release DAG (prepare -> evaluate -> validate -> publish).
# `evaluate` запускает инференс, поэтому это LIVE-цель (выполняется человеком).
# Если run-каталог уже существует, `evaluate` пропускает инференс (идемпотентно),
# поэтому хвост (validate + publish) — только CPU. Bootstrap-посев (v1) публикуется
# напрямую через `pipeline/publish.py --bootstrap` (без gate), не через эту цель.
RELEASE ?= v2-structured
RELEASE_EVAL ?= eval_v1

.PHONY: release
release: ## prepare -> evaluate -> validate -> publish (LIVE; evaluate запускает инференс)
	$(LIVE_GUARD)
	@KEY=$$($(PY) pipeline/prepare.py --release $(RELEASE) --eval $(RELEASE_EVAL) 2>/dev/null | tail -1); \
	echo "  run_key: $$KEY"; \
	$(PY) pipeline/evaluate.py --run-key "$$KEY" --repeat 2 \
	  --experiment intake-release \
	  --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" || exit 1; \
	$(PY) pipeline/validate.py --run-key "$$KEY" --profile release \
	  --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" || exit 1; \
	$(PY) pipeline/publish.py --run-key "$$KEY" \
	  --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" || exit 1

# rollback (CPU-часть: переключение MLflow-алиаса + переписывание указателя + событие в истории).
# Docker recreate + smoke-тест (шаги 4-6 runbook) выполняется человеком.
.PHONY: rollback
rollback: ## Откатить production на предыдущий релиз (CPU-часть; smoke — вручную)
	$(PY) pipeline/rollback.py --reason "$(REASON)" --operator "$(OPERATOR)" \
	  --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}"

# FastAPI-сервис. Отдаёт релиз из releases/current.json.
# LLM_BACKEND=fake работает только на CPU (без Ollama); live curl-проверка
# выполняется человеком и требует ALLOW_LIVE_LLM=1, как и другие live-цели.
.PHONY: serve
serve: ## Запустить FastAPI-сервис (LIVE, если не LLM_BACKEND=fake)
	@if [ "$${LLM_BACKEND:-ollama}" != "fake" ] && [ "$(ALLOW_LIVE_LLM)" != "1" ]; then \
	  echo "refusing: live serve needs ALLOW_LIVE_LLM=1 in the operator's shell"; \
	  exit 1; \
	fi
	ALLOW_LIVE_LLM=1 LLM_BACKEND=$${LLM_BACKEND:-ollama} \
	.venv/bin/uvicorn app.service.main:app --host 127.0.0.1 --port 8000

# мониторинг + drift replay. Оба — только CPU:
# `monitor` читает logs/requests.jsonl + eval-метрики активного релиза;
# `replay` шлёт POST-набор в работающий сервис (LLM_BACKEND=fake подходит для
# smoke). Live-шаги (replay против реального релиза, rollback с docker recreate)
# выполняются человеком.
REPLAY_DATASET ?= eval/drift_v1.jsonl
REPLAY_N ?= 40
REPLAY_SEED ?= 11
WINDOW ?= 50

.PHONY: monitor
monitor: ## Оценить последние N записей request-лога по сигналам
	$(PY) -m monitoring.report --window $(WINDOW)

.PHONY: replay
replay: ## Прогнать набор против работающего сервиса (нужен `make serve`)
	$(PY) scripts/replay_traffic.py --dataset $(REPLAY_DATASET) --n $(REPLAY_N) --seed $(REPLAY_SEED)

# cost & resources — генерируется из закоммиченных eval-артефактов
# (не пишется вручную). Читает artifacts/reference/<ref>/metrics.json + lineage.json.
RESOURCES_REF ?= v2@eval_v1

.PHONY: facts
facts: ## Сгенерировать docs/resources.md + artifacts/passport_facts.json
	$(PY) scripts/generate_resources.py --ref $(RESOURCES_REF)
	$(PY) scripts/collect_facts.py

# финальное сравнение — baseline + V2 на eval_v1 (--repeat 2), затем gate.
# V2 ожидается PASS release gate; baseline — FAIL.
# Результат gate отчитывается, а не роняет make (провал baseline — и есть цель).
EVAL_RELEASES ?= v1-baseline v2-structured

.PHONY: live-eval
live-eval: ## baseline + V2 на eval_v1 (--repeat 2) + gate (LIVE)
	$(LIVE_GUARD)
	@for r in $(EVAL_RELEASES); do \
	  echo "=== live-eval: $$r ==="; \
	  OUT=$$($(PY) pipeline/evaluate.py --release "$$r" --eval eval_v1 --repeat 2 \
	    --experiment intake-release \
	    --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" 2>/dev/null) || exit 1; \
	  DIR=$$(echo "$$OUT" | grep -oE 'dir=[^ ]+' | head -1 | sed 's/dir=//'); \
	  echo "  run dir: $$DIR"; \
	  $(PY) pipeline/validate.py --run-dir "$$DIR" --profile release \
	    --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" \
	    && echo "  [gate] $$r: PASSED" || echo "  [gate] $$r: FAILED"; \
	done
