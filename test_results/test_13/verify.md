# H13 — clean-clone verification (result)

**Date:** 2026-12-18
**Clean clone:** fresh `git clone` into a throwaway dir, at commit `2f5601b`
(matches `origin/main`). No pre-existing `.venv`, `mlruns/`, or `artifacts/runs/`.

## What was verified (CPU-only)

`make setup` (clean Python 3.12 venv) followed by `make ci-local`, which runs:

- `ruff check .` — clean
- `scripts/check_no_secrets.py` — clean
- `pipeline.dataset --verify` — manifest hashes OK
- `pytest` — **263 passed**
- `docker build` (`LLM_BACKEND=fake`) — image builds
- `scripts/smoke_test.sh` against the running container — **`SMOKE OK`**

Result: **PASS** — the repo is self-contained and the README commands run as
documented from a clean checkout.

## Notes

- `smoke.log` is the fake-backend smoke output, captured from a fresh
  reproduction against the clean clone's built image (the service correctly
  serves `v3-fast` mv4 from the committed `releases/current.json`). The smoke
  test is deterministic, so this is representative of the run.
- The service reads its release from the mounted `releases/current.json`; with
  `LLM_BACKEND=fake` it returns a schema-valid, unrouted result, so the golden
  department check is skipped (by design — see `scripts/smoke_test.sh`).
- State-dependent commands (`make rollback`, `make replay`, `make monitor`) read
  gitignored/local state (`artifacts/runs/`, `logs/requests.jsonl`) and are
  verified on the working directory, not a clean clone (see H9).
