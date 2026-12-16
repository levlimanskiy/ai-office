# intake-service (PLAN.md §9.3). Service runtime only: fastapi, uvicorn,
# pydantic(-settings), httpx, pyyaml. No MLflow, no heavy ML deps.
#
# Base image pinned by digest (VERIFY'd 2026-12-16 on this host:
#   docker pull python:3.12-slim
#   docker inspect --format='{{index .RepoDigests 0}}' python:3.12-slim
#   -> python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016)
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# identity (PLAN.md §9.3 image-tag convention + OCI labels)
ARG GIT_SHA=dev
ARG IMAGE_TAG=dev
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 GIT_SHA=$GIT_SHA IMAGE_TAG=$IMAGE_TAG

WORKDIR /app

# service deps only (requirements.txt is compiled from requirements/service.in)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY configs ./configs
COPY prompts ./prompts

# non-root runtime user (uid 1000). logs/ is a writable bind mount;
# releases/ is read-only (the service only reads releases/current.json).
RUN useradd -u 1000 -m app \
    && mkdir -p logs releases \
    && chown -R app:app logs releases
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status==200 else 1)"

# one uvicorn worker only: Ollama serves one request at a time, so extra
# workers only duplicate queues. Concurrency is limited in-app with
# asyncio.Semaphore(1) + a queue-wait timeout (-> HTTP 503 `busy`).
CMD ["uvicorn", "app.service.main:app", "--host", "0.0.0.0", "--port", "8000"]
