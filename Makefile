# Makefile — single entry point for all commands (PLAN.md §16)
# P1 provides: setup, preflight, test, lint.
# P2 adds: gen-data, verify-data.
# The remaining targets (eval, release, rollback, mlflow-up,
# api-up, airflow-up, smoke, replay, monitor, ci-local, facts) are added as their
# phases land (P3–P13).

SHELL := /usr/bin/env bash
UV ?= $(shell command -v uv 2>/dev/null || echo "$(HOME)/.local/bin/uv")
PY := .venv/bin/python
RUFF := .venv/bin/ruff

.DEFAULT_GOAL := help

.PHONY: help
help:
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

.PHONY: setup
setup: ## Create the Python 3.12 venv and install dev requirements
	$(UV) venv --python 3.12 .venv
	VIRTUAL_ENV=$$PWD/.venv $(UV) pip install -r requirements-dev.txt

.PHONY: preflight
preflight: ## Host preflight checks (PLAN.md P0)
	bash scripts/preflight.sh

.PHONY: test
test: ## Run the test suite (all LLM paths mocked)
	$(PY) -m pytest

.PHONY: lint
lint: ## Run ruff
	$(RUFF) check .

.PHONY: gen-data
gen-data: ## Regenerate synthetic eval/dev datasets + manifest (deterministic, seed 42)
	$(PY) scripts/gen_synthetic_docs.py

.PHONY: verify-data
verify-data: ## Dataset integrity checks (ids, enums, INNs, grounding, hashes)
	$(PY) pipeline/dataset.py --verify

# P11: run the CI checks locally (PLAN.md §15). Same commands as .github/workflows/ci.yml:
# a clean venv (ruff -> check_no_secrets -> dataset --verify -> pytest) plus a docker
# build run with LLM_BACKEND=fake + smoke_test.sh. No Ollama, no GPU, no API keys.
.PHONY: ci-local
ci-local: ## P11: run the CI checks locally (clean venv + docker build LLM_BACKEND=fake)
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

# --- live targets (PLAN.md §0.2: refuse unless ALLOW_LIVE_LLM=1 + >=14 GB VRAM free) ---
define LIVE_GUARD
@if [ "$(ALLOW_LIVE_LLM)" != "1" ]; then \
  echo "refusing: live target needs ALLOW_LIVE_LLM=1 (PLAN.md §0.2 — human handoff)"; \
  exit 1; \
fi
FREE_MB=$$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -1); \
if [ "$$FREE_MB" -lt 14336 ]; then \
  echo "refusing: need >= 14 GB free VRAM, have $$FREE_MB MB"; \
  exit 1; \
fi
endef

.PHONY: live-probe
live-probe: ## H2: schema-keyword probe + pure-JSON + chars/token per candidate (LIVE)
	$(LIVE_GUARD)
	$(PY) scripts/probe_ollama_schema.py

.PHONY: mlflow-up
mlflow-up: ## Start the MLflow tracking server (compose, 127.0.0.1:5000)
	docker compose up -d mlflow

.PHONY: mlflow-down
mlflow-down: ## Stop the MLflow tracking server
	docker compose down mlflow

.PHONY: api-up
api-up: ## Start the api service (compose, 127.0.0.1:8000)
	docker compose up -d api

.PHONY: airflow-up
airflow-up: ## Start the Airflow orchestrator (compose, orchestration profile)
	docker compose --profile orchestration up -d airflow

.PHONY: smoke
smoke: ## Hit a RUNNING api service: /health, /version, one /predict
	BASE_URL=http://127.0.0.1:8000 bash scripts/smoke_test.sh

# H3: bake-off — baseline pipeline on dev_v1, one candidate at a time (VRAM exclusivity)
BAKEOFF_MODELS ?= qwen2.5:14b gemma4:12b qwen2.5:7b

.PHONY: live-bakeoff
live-bakeoff: ## H3: run all candidates on dev_v1 into intake-model-selection (LIVE)
	$(LIVE_GUARD)
	@for m in $(BAKEOFF_MODELS); do \
	  echo "=== bake-off: $$m ==="; \
	  $(PY) pipeline/evaluate.py --release v1-baseline --eval dev_v1 --model "$$m" \
	    --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" || exit 1; \
	done

# H4: ablation ladder — 5 rungs, same model (qwen2.5:14b), dev_v1,
# experiment intake-v2-ablation. Order matters: L0 -> L4.
ABLATION_RUNGS ?= v1-baseline v2-abl-prompt v2-abl-schema v2-abl-normalize v2-structured

.PHONY: live-ablation
live-ablation: ## H4: run the 5-rung ablation ladder on dev_v1 (LIVE)
	$(LIVE_GUARD)
	@for r in $(ABLATION_RUNGS); do \
	  echo "=== ablation: $$r ==="; \
	  $(PY) pipeline/evaluate.py --release "$$r" --eval dev_v1 \
	    --experiment intake-v2-ablation \
	    --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" || exit 1; \
	done

# P7: release DAG (prepare -> evaluate -> validate -> publish).
# `evaluate` runs inference, so this is a LIVE target (human handoff H6).
# If the run dir already exists, `evaluate` skips inference (idempotent), so the
# tail (validate + publish) is CPU-only. Bootstrap seeds (v1) are published via
# `pipeline/publish.py --bootstrap` directly (no gate), not through this target.
RELEASE ?= v2-structured
RELEASE_EVAL ?= eval_v1

.PHONY: release
release: ## P7: prepare -> evaluate -> validate -> publish (LIVE; evaluate runs inference)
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

# P7: rollback (CPU half: MLflow alias flip + pointer rewrite + history event).
# The Docker recreate + smoke test (runbook steps 4-6) is the H9 handoff.
.PHONY: rollback
rollback: ## P7: roll back production to the previous release (CPU half; smoke is H9)
	$(PY) pipeline/rollback.py --reason "$(REASON)" --operator "$(OPERATOR)" \
	  --mlflow-uri "$${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}"

# P8: FastAPI service (PLAN.md §13). Serves the release from releases/current.json.
# LLM_BACKEND=fake runs CPU-only (no Ollama); the live curl check (acceptance,
# §16-P8) is a human handoff and needs ALLOW_LIVE_LLM=1 like the other live targets.
.PHONY: serve
serve: ## P8: run the FastAPI service (LIVE unless LLM_BACKEND=fake)
	@if [ "$${LLM_BACKEND:-ollama}" != "fake" ] && [ "$(ALLOW_LIVE_LLM)" != "1" ]; then \
	  echo "refusing: live serve needs ALLOW_LIVE_LLM=1 (PLAN.md §0.2 — human handoff)"; \
	  exit 1; \
	fi
	ALLOW_LIVE_LLM=1 LLM_BACKEND=$${LLM_BACKEND:-ollama} \
	.venv/bin/uvicorn app.service.main:app --host 127.0.0.1 --port 8000

# P12: monitoring + drift replay (PLAN.md §14.1, §14.3). Both are CPU-only:
# `monitor` reads logs/requests.jsonl + the active release's eval metrics;
# `replay` POSTs a dataset to a running service (LLM_BACKEND=fake is fine for a
# smoke). The live T1'/T3/T4/T6 steps (replay against a real release, rollback
# with docker recreate) are the H9 handoff.
REPLAY_DATASET ?= eval/drift_v1.jsonl
REPLAY_N ?= 40
REPLAY_SEED ?= 11
WINDOW ?= 50

.PHONY: monitor
monitor: ## P12: score the last N request-log records against the §14.2 signals
	$(PY) -m monitoring.report --window $(WINDOW)

.PHONY: replay
replay: ## P12: replay a dataset against a running service (needs `make serve`)
	$(PY) scripts/replay_traffic.py --dataset $(REPLAY_DATASET) --n $(REPLAY_N) --seed $(REPLAY_SEED)

# P12: §14.5 cost & resources — generated from the committed eval artifacts
# (not typed by hand). Reads artifacts/reference/<ref>/metrics.json + lineage.json.
RESOURCES_REF ?= v2@eval_v1

.PHONY: facts
facts: ## P12/P13: generate docs/resources.md (§14.5) + artifacts/passport_facts.json (P13)
	$(PY) scripts/generate_resources.py --ref $(RESOURCES_REF)
	$(PY) scripts/collect_facts.py

# H5: final comparison — baseline + V2 on eval_v1 (--repeat 2), then the gate.
# V2 is expected to PASS the release gate; the baseline is expected to FAIL it.
# The gate result is reported, not a make error (a failed baseline is the point).
EVAL_RELEASES ?= v1-baseline v2-structured

.PHONY: live-eval
live-eval: ## H5: baseline + V2 on eval_v1 (--repeat 2) + gate (LIVE)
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
