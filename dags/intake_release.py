from __future__ import annotations

from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param

PY = "cd /opt/project && /opt/intake-venv/bin/python -m"

with DAG(
    dag_id="intake_release",
    schedule=None,
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    tags=["mlops", "intake"],
    params={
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
