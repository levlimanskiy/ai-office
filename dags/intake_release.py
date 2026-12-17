"""intake_release DAG (PLAN.md §12, P10).

Single manual DAG that drives the release pipeline:

    prepare ──▶ evaluate ──▶ validate ──▶ publish

Each task calls the SAME CLI used by `make release`, inside the project venv at
``/opt/intake-venv`` (the Airflow base image's Python is separate, so their
constrained deps never clash).

XCom contract: ``prepare`` writes all logging to **stderr** and prints ONLY the
run key as the last stdout line; ``BashOperator`` pushes that last line to XCom,
which the downstream tasks pull via ``ti.xcom_pull(task_ids='prepare')``.

Airflow 3 authoring API: ``airflow.sdk`` for ``DAG``/``Param`` and the
``standard`` provider for ``BashOperator`` (VERIFY'd against
``apache/airflow:3.4.1`` with ``airflow dags list-import-errors``).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param

# The project lives at /opt/project (REPO, per pipeline/*.py); the pipeline CLIs
# run in the project venv, not Airflow's Python.
PY = "cd /opt/project && /opt/intake-venv/bin/python -m"

with DAG(
    dag_id="intake_release",
    schedule=None,  # manual only
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    tags=["mlops", "intake"],
    params={
        # release NAME (resolved to configs/releases/<name>.yaml by prepare) —
        # NOT a path: pipeline.prepare --release takes the name.
        "release_config": Param("v2-structured", type="string"),
        "eval_version": Param("eval_v1", type="string"),
        "gate_profile": Param("release", enum=["release", "baseline_floor"]),
    },
) as dag:
    prepare = BashOperator(
        task_id="prepare",
        bash_command=(
            PY
            + " pipeline.prepare"
            + " --release {{ params.release_config }}"
            + " --eval {{ params.eval_version }}"
        ),
    )
    evaluate = BashOperator(
        task_id="evaluate",
        retries=2,
        retry_delay=timedelta(seconds=30),
        # Serialize GPU (Ollama) access: one slot, so only one evaluate at a time.
        pool="ollama_gpu",
        bash_command=(
            PY
            + " pipeline.evaluate"
            + " --run-key {{ ti.xcom_pull(task_ids='prepare') }}"
        ),
    )
    validate = BashOperator(
        task_id="validate",
        retries=0,
        bash_command=(
            PY
            + " pipeline.validate"
            + " --run-key {{ ti.xcom_pull(task_ids='prepare') }}"
            + " --profile {{ params.gate_profile }}"
        ),
    )
    publish = BashOperator(
        task_id="publish",
        retries=1,
        bash_command=(
            PY
            + " pipeline.publish"
            + " --run-key {{ ti.xcom_pull(task_ids='prepare') }}"
        ),
    )
    prepare >> evaluate >> validate >> publish
