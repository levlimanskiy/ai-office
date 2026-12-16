# MLflow tracking server (PLAN.md §9.4). SQLite backend + proxied artifacts.
FROM python:3.12-slim

WORKDIR /mlflow
RUN pip install --no-cache-dir mlflow==3.18.1

# data lives in the mlflow_data volume (mlflow.db + artifacts/)
EXPOSE 5000
CMD ["mlflow", "server", "--host", "0.0.0.0", "--port", "5000", \
     "--backend-store-uri", "sqlite:////mlflow/mlflow.db", \
     "--artifacts-destination", "/mlflow/artifacts", "--serve-artifacts"]
