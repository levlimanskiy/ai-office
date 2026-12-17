# MLflow tracking server (PLAN.md §9.4). SQLite backend + proxied artifacts.
FROM python:3.12-slim

WORKDIR /mlflow
RUN pip install --no-cache-dir mlflow==3.18.1

# data lives in the mlflow_data volume (mlflow.db + artifacts/)
EXPOSE 5000
# --allowed-hosts REPLACES MLflow's default allowlist (localhost + private IPs),
# so it must list every Host header we accept: localhost (healthcheck / local)
# and the compose service name `mlflow` (the DAG's MLFLOW_TRACKING_URI).
CMD ["mlflow", "server", "--host", "0.0.0.0", "--port", "5000", \
     "--backend-store-uri", "sqlite:////mlflow/mlflow.db", \
     "--artifacts-destination", "/mlflow/artifacts", "--serve-artifacts", \
     "--allowed-hosts", "localhost,localhost:*,mlflow,mlflow:*"]
