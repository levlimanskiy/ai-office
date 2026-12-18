# UI Screenshots Checklist (A3)

> **A3 (feedback):** these are the UI screenshots **you** should take (the agent
> cannot drive a browser). Save each under `docs/screenshots/` with the exact
> filename below. The agent will reference them in `docs/evidence.md` and the
> passport once they exist.
>
> **When to take them:** after H10 (publish v3) and H11 (drift + rollback),
> while MLflow and Airflow are still up. Take them on the **final** state
> (v2 live, v3 rolled back) so the screenshots match the end state.

## MLflow (http://localhost:5000)

| # | What to capture | Filename | Notes |
|---|---|---|---|
| 1 | MLflow runs list (experiment `intake-model-selection`) | `mlflow_runs.png` | show v1, v2, v3 runs with their metrics |
| 2 | MLflow registry — model `intake-pipeline` versions + aliases | `mlflow_registry.png` | show `production` = v2-structured (mv5), `previous` = v2-structured (mv3) (after H14 re-publish) |
| 3 | MLflow trace detail (one `/predict` request) | `mlflow_trace.png` | show the trace with release/prompt/schema versions |

## Airflow (http://localhost:8080)

| # | What to capture | Filename | Notes |
|---|---|---|---|
| 4 | Airflow DAG graph (the intake DAG) | `airflow_graph.png` | show the DAG structure (evaluate → validate → publish) |
| 5 | Airflow runs list (success + blocked + rerun) | `airflow_runs.png` | show the three demo runs with their states |
| 6 | Airflow blocked run detail (v3-fast on eval_v2) | `airflow_blocked.png` | show `validate` failed → `publish` is `upstream_failed` |

## Service (http://localhost:8000)

| # | What to capture | Filename | Notes |
|---|---|---|---|
| 7 | Service `/health` endpoint (v2 live) | `service_health.png` | show the service is healthy on v2 |
| 8 | Service `/predict` response (one request) | `service_predict.png` | show a real prediction with the v2 release |

## Notes

- **Resolution:** 1920×1080 or higher; full-page if the content is long.
- **No secrets:** make sure no API keys, tokens, or personal data are visible.
- **Timestamps:** include the date/time in the screenshot (or note it in the
  filename) so the evidence is dated.
- **Final state:** take these after H12 (rollback) so the screenshots match the
  end state (v2 live, v3 rolled back).
