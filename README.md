# LLM Document Intake Service

> MLOps final project — take a small model system through its full lifecycle
> (PLAN.md, Path A: local LLM on Ollama).
> **Status: in progress** — being built phase-by-phase per `PLAN.md`.

## What it does
Takes the extracted text of an incoming business document and routes it to the right
department, extracting a fixed set of metadata fields — with a quality gate, versioning,
a reproducible pipeline, a FastAPI service, and a documented rollback path.

## Layout
See `PLAN.md` §5 for the full tree.

## Getting started
```bash
make setup      # create the Python 3.12 venv + install dev requirements
make test       # run the (mocked) test suite
make lint       # ruff
make preflight  # host checks (PLAN.md P0)
```

## Docker (P9)
The `api` service runs in Docker against the **host** Ollama (PLAN.md §9).
The base image is pinned by digest; the image tag convention is
`intake-service:<release_id>-<git_sha7>`.

```bash
# build (CPU-only; no inference)
IMAGE_TAG="v2-structured-$(git rev-parse --short HEAD)" docker compose build api

# run with the real backend (needs the GPU — a human handoff, H7)
# .env must have LLM_BACKEND=ollama and IMAGE_TAG set
docker compose up -d api
bash scripts/smoke_test.sh        # /health, /version, golden /predict
docker compose down api
```

`scripts/smoke_test.sh` enforces the golden `/predict` department only when the
service runs with the real Ollama backend; with `LLM_BACKEND=fake` it verifies
health + version + response shape (CPU-only, safe for the agent/CI).

### Container → host Ollama (the part that usually breaks)
The `api` service reaches Ollama on the host via
`extra_hosts: ["host.docker.internal:host-gateway"]` and
`OLLAMA_BASE_URL=http://host.docker.internal:11434`. If `/predict` times out or
returns 502/503, run this ladder in order and stop at the first failing rung
(PLAN.md §9.2):

| # | Check | Command |
|---|---|---|
| 1 | host Ollama reachable | `curl -s localhost:11434/api/version` |
| 2 | wildcard bind (not `127.0.0.1`) | `ss -ltnp \| grep 11434` |
| 3 | container → host path | `docker run --rm --add-host=host.docker.internal:host-gateway curlimages/curl -s http://host.docker.internal:11434/api/version` |
| 4 | firewall: allow the Docker bridge range to 11434 (do **not** expose 11434 to the LAN) | `sudo ufw allow from 172.16.0.0/12 to any port 11434 proto tcp` |
| 5 | custom `host-gateway-ip` / rootless Docker use a different host address — set `OLLAMA_BASE_URL` accordingly | `systemctl cat ollama`, `/etc/docker/daemon.json` |
| 6 | fallback: `network_mode: host` for `api`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`, drop the `ports:` mapping | (Linux only; a fallback, not the default) |

Rungs 1–3 were verified in H1 (`handoff/results/H1/ladder.log`).

## Airflow (P10)
A single manual DAG `intake_release` drives the release pipeline
(`prepare → evaluate → validate → publish`), calling the **same** CLIs as `make
release` inside a dedicated project venv (`/opt/intake-venv`) so the pipeline's
deps never clash with Airflow's (PLAN.md §12). `evaluate` runs on a 1-slot
`ollama_gpu` pool to serialize GPU access and has `retries=2`.

```bash
# build + bring up the orchestrator (mlflow + airflow standalone)
docker compose --profile orchestration build airflow
docker compose --profile orchestration up -d airflow

# sanity (CPU-only, no inference)
docker compose run --rm airflow airflow dags list-import-errors   # expect: empty
docker compose run --rm airflow airflow dags list                 # expect: intake_release

# the four §12 demonstrations (LIVE — a human handoff, H8)
export ALLOW_LIVE_LLM=1 OLLAMA_BASE_URL=http://localhost:11434
bash scripts/airflow_evidence.sh
docker compose --profile orchestration down
```

`scripts/airflow_evidence.sh` captures the dependency graph, a successful run
(`v2-structured`/`eval_v1`), a blocked run (`v3-fast`/`eval_v1`, asserting
`releases/current.json` is byte-identical), and the retry/idempotent-rerun
demonstrations under `artifacts/airflow/`. See `handoff/H8-P10-airflow.md`.

## Notes
- `FakeClient` is used **only** in tests/CI. All reported quality numbers come from real
  Ollama inference (see `artifacts/reference/` and MLflow).
- No real PII: all documents are synthetic with generated, checksum-valid INNs.
