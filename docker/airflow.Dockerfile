# Airflow 3 orchestrator (PLAN.md §12, P10).
#
# Two separate Pythons so their constrained deps never clash:
#   - Airflow's own Python (base image) — scheduler / webserver / triggerer.
#   - /opt/intake-venv — the project venv, built from requirements-pipeline.txt.
#     The DAG's BashOperator tasks invoke /opt/intake-venv/bin/python directly,
#     so the pipeline's mlflow/fastapi/etc. never fight Airflow's pins.
#
# Base pinned to a specific Airflow 3 release (VERIFY'd 2026-12-17 on this host:
#   docker pull apache/airflow:3.4.1-python3.12).
# Airflow 3 moved authoring imports to `airflow.sdk` and operators to the
# `standard` provider — the DAG (dags/intake_release.py) is written against that.
FROM apache/airflow:3.4.1-python3.12

# The base image runs as the `airflow` user, which cannot write to /opt. Do the
# setup steps as root; the compose service overrides the runtime user to the
# host uid (1000) so the DAG's writes to releases/ + artifacts/ stay human-owned.
USER root

# --- project venv (separate from Airflow's Python) ---
# Copy only the lockfile first so the (slow) pip install is layer-cached.
COPY requirements-pipeline.txt /tmp/requirements-pipeline.txt
RUN python -m venv /opt/intake-venv \
    && /opt/intake-venv/bin/python -m pip install --no-cache-dir --upgrade pip \
    && /opt/intake-venv/bin/pip install --no-cache-dir -r /tmp/requirements-pipeline.txt \
    && rm -f /tmp/requirements-pipeline.txt

# --- project source (REPO = /opt/project, per pipeline/*.py: Path(__file__).parent.parent) ---
# The pipeline CLIs resolve REPO as the grandparent of pipeline/, so the tree
# must sit at /opt/project/{app,pipeline,configs,prompts,eval}.
COPY app/      /opt/project/app/
COPY pipeline/ /opt/project/pipeline/
COPY configs/  /opt/project/configs/
COPY prompts/  /opt/project/prompts/
COPY eval/     /opt/project/eval/
# lineage.collect_lineage reads REPO/requirements-pipeline.txt for its sha256,
# so it must live in the project tree (not just /tmp for the pip install).
COPY requirements-pipeline.txt /opt/project/requirements-pipeline.txt

# releases/, artifacts/, logs/ are runtime state — bind-mounted in compose
# (host-owned, so the human can read/modify what the DAG writes). Create the
# dirs so the image is self-consistent even if a mount is missing.
RUN mkdir -p /opt/project/releases /opt/project/artifacts /opt/project/logs

# --- DAG ---
# The DAG folder is $AIRFLOW_HOME/dags. In compose, AIRFLOW_HOME is bind-mounted
# (host-owned) and ./dags is mounted on top of $AIRFLOW_HOME/dags, so the DAG is
# always the repo's dags/intake_release.py — no COPY needed here.
