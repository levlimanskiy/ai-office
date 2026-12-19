# Airflow 3 оркестратор.
#
# Два отдельных Python, чтобы их ограниченные зависимости не конфликтовали:
#   - собственный Python Airflow (базовый образ) — scheduler / webserver / triggerer.
#   - /opt/intake-venv — venv проекта, собирается из requirements-pipeline.txt.
#     Задачи BashOperator в DAG вызывают /opt/intake-venv/bin/python напрямую,
#     поэтому mlflow/fastapi и т.п. пайплайна не конфликтуют с пинами Airflow.
#
# База закреплена на конкретной версии Airflow 3 (проверено 2026-12-17 на этом хосте:
#   docker pull apache/airflow:3.4.1-python3.12).
# В Airflow 3 импорты для authoring перенесены в `airflow.sdk`, а операторы —
# в `standard` provider — DAG (dags/intake_release.py) написан под это.
FROM apache/airflow:3.4.1-python3.12

# Базовый образ работает от пользователя `airflow`, у которого нет записи в /opt.
# Шаги настройки выполняем от root; compose-сервис переопределяет рантайм-пользователя
# на uid хоста (1000), чтобы записи DAG в releases/ + artifacts/ оставались
# владением человека.
USER root

# --- venv проекта (отдельный от Python Airflow) ---
# Сначала копируем только lockfile, чтобы (долгий) pip install кэшировался слоем.
COPY requirements-pipeline.txt /tmp/requirements-pipeline.txt
RUN python -m venv /opt/intake-venv \
    && /opt/intake-venv/bin/python -m pip install --no-cache-dir --upgrade pip \
    && /opt/intake-venv/bin/pip install --no-cache-dir -r /tmp/requirements-pipeline.txt \
    && rm -f /tmp/requirements-pipeline.txt

# --- исходники проекта (REPO = /opt/project, по pipeline/*.py: Path(__file__).parent.parent) ---
# CLI пайплайна разрешают REPO как «прадедушку» pipeline/, поэтому дерево
# должно лежать в /opt/project/{app,pipeline,configs,prompts,eval}.
COPY app/      /opt/project/app/
COPY pipeline/ /opt/project/pipeline/
COPY configs/  /opt/project/configs/
COPY prompts/  /opt/project/prompts/
COPY eval/     /opt/project/eval/
# lineage.collect_lineage читает REPO/requirements-pipeline.txt для его sha256,
# поэтому он должен лежать в дереве проекта (а не только в /tmp для pip install).
COPY requirements-pipeline.txt /opt/project/requirements-pipeline.txt

# releases/, artifacts/, logs/ — рантайм-состояние — bind-монтируются в compose
# (владение хостом, чтобы человек мог читать/менять то, что пишет DAG). Создаём
# каталоги, чтобы образ был самодостаточным, даже если монтирование отсутствует.
RUN mkdir -p /opt/project/releases /opt/project/artifacts /opt/project/logs

# --- DAG ---
# Папка DAG — это $AIRFLOW_HOME/dags. В compose AIRFLOW_HOME bind-монтируется
# (владение хостом), а ./dags монтируется поверх $AIRFLOW_HOME/dags, поэтому DAG
# всегда — dags/intake_release.py из репозитория — COPY здесь не нужен.
