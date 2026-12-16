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

## Notes
- `FakeClient` is used **only** in tests/CI. All reported quality numbers come from real
  Ollama inference (see `artifacts/reference/` and MLflow).
- No real PII: all documents are synthetic with generated, checksum-valid INNs.
