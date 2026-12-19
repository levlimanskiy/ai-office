# MLflow tracking-сервер. SQLite-бэкенд + проксируемые артефакты.
FROM python:3.12-slim

WORKDIR /mlflow
RUN pip install --no-cache-dir mlflow==3.18.1

# данные лежат в томе mlflow_data (mlflow.db + artifacts/)
EXPOSE 5000
# --allowed-hosts ЗАМЕНЯЕТ allowlist MLflow по умолчанию (localhost + private IPs),
# поэтому в нём должен быть каждый принимаемый Host-заголовок: localhost
# (healthcheck / локально) и имя compose-сервиса `mlflow` (MLFLOW_TRACKING_URI DAG).
CMD ["mlflow", "server", "--host", "0.0.0.0", "--port", "5000", \
     "--backend-store-uri", "sqlite:////mlflow/mlflow.db", \
     "--artifacts-destination", "/mlflow/artifacts", "--serve-artifacts", \
     "--allowed-hosts", "localhost,localhost:*,mlflow,mlflow:*"]
