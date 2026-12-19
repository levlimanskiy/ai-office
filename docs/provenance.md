# Provenance — lineage релизов и закоммиченные reference-доказательства

Каждое число в этом отчёте скопировано из закоммиченных артефактов
(`releases/`, `artifacts/reference/`, `artifacts/runs/`, `configs/gate.yaml`)
или из git-истории. Ничего здесь не оценено.

## Lineage релизов (`releases/history.jsonl`)

Шесть событий, по порядку:

| # | событие | release_id | model_version | run_key | когда (UTC) | gate |
|---|-------|-----------|:---:|---------|----------|------|
| 1 | bootstrap | `v1-baseline` | 1 | `59ee757cb7a2` | 2026-12-16 13:00:00 | bootstrap (bypass) |
| 2 | publish | `v2-structured` | 2 | `f26b0e908e0e` | 2026-12-16 13:00:05 | passed |
| 3 | publish | `v2-structured` | 3 | `59c092a4f9d3` | 2026-12-17 07:44:51 | passed |
| 4 | publish | `v3-fast` | 4 | `d417b33f2d1a` | 2026-12-18 09:14:06 | passed |
| 5 | rollback | `v2-structured` | 3 | `59c092a4f9d3` | 2026-12-18 11:13:25 | (откат к событию 3) |
| 6 | publish | `v2-structured` | 5 | `1c1e8acaf3a3` | 2026-12-18 12:40:18 | passed |

`releases/current.json` указывает на событие 6 — ре-публикацию `v2-structured`
(model_version 5, прогон `1c1e8acaf3a3`) — с `previous` = событие 3
(`v2-structured`, model_version 3, прогон `59c092a4f9d3`). Событие 6 — демо
успеха (Airflow Demo 2), которое ре-опубликовало `v2-structured` на `eval_v1`
и создало новую MLflow-версию модели (mv5). `v3-fast` (mv4) помечен
`rolled_back` в MLflow.

## Почему две публикации `v2-structured` (mv2 vs mv3)

Это **не** дубликат. Один и тот же `release_id` опубликован дважды, потому что
между двумя публикациями изменились три вещи, поэтому вторая публикация —
действительно другой артефакт (новая MLflow-версия модели):

| | **mv2** (`f26b0e908e0e`) | **mv3** (`59c092a4f9d3`, previous) |
|---|---|---|
| опубликовано (UTC) | 2026-12-16 13:00:05 | 2026-12-17 07:44:51 |
| хост | `NewHorizons` (bare metal, RTX 3090) | `9787a408e5a6` (контейнер) |
| `code_sha256` | `e638bc26d034…` | `f0f7618f013e…` |
| gate (raw file sha256) | `1a7a59c1fc1d…` = 2026-12-16 «калибровка/валидация/заморозка gate» (**vram IN**) | `f4de86b9f0b7…` = 2026-12-17 «убрать vram_peak_gb» (**vram убрана**) |
| вердикт gate | passed | passed |
| `vram_peak_gb` (метрики) | **9.363** (измерено) | n/a (нет NVIDIA toolkit в контейнере) |

То есть mv3 — ре-публикация того же логического релиза после (a) изменения кода,
(b) изменения gate (проверка `vram_peak_gb` была убрана — см. ниже) и
(c) переноса среды прогона с bare metal на контейнер. Версия модели
увеличилась 2 → 3 именно по этой причине.

## История версий `configs/gate.yaml`

Gate-файл менялся трижды. Raw-file sha256 (что записывает `lineage.json`) и
canonical sha256 (что записывает `gate_report.json`, т.е. разобранный конфиг) —
разные хеш-функции одного и того же содержимого:

| дата | изменение | raw sha256 | canonical sha256 | `vram_peak_gb` |
|--------|--------|-----------|------------------|:---:|
| 2026-12-16 | начальный замороженный gate | `1a7a59c1fc1d…` | `c23fc860a8ae…` | **присутствует** |
| 2026-12-17 | убрать `vram_peak_gb` (решение автора) | `f4de86b9f0b7…` | `1d8be6a63aa3…` | убрана |
| 2026-12-17 | добавить опциональную `routing_macro_f1_long` | `19e61ebab42f…` | `0b0be0f57f56…` | убрана |

**Текущий** `configs/gate.yaml` — коммит от 2026-12-17 «monitoring, drift,
degradation & rollback» (canonical `0b0be0f57f56…`). Удаление `vram_peak_gb`
задокументировано в `gate.yaml` L41–45 и в ADR-002: Airflow DAG запускает
`evaluate` в контейнере без NVIDIA toolkit, поэтому `nvidia-smi` недоступен и
метрика всегда n/a.

## Закоммиченные reference-доказательства (`artifacts/reference/`)

`artifacts/reference/v2@eval_v1/` — CI-замена live gate
(`tests/pipeline/test_reference_gate.py`). Это **не** копия mv3. Это
**bare-metal прогон mv2** (`f26b0e908e0e`), выбран намеренно:

- mv2 — единственный прогон `v2-structured` с **реальным** `vram_peak_gb`
  (9.363 GB, измерено на RTX 3090). Контейнерные прогоны (mv3 и более ранний
  `7265c38bb38b`) имеют `vram_peak_gb = null`, потому что в контейнере нет
  NVIDIA toolkit.
- mv2 **прошёл оригинальный vram-IN gate** (`c23fc860a8ae…`). Поэтому это
  самое сильное, наименее двусмысленное доказательство, что `v2-structured`
  проходит планку.
- Закоммиченный `gate_report.json` перепечатывается под **текущий** gate
  (`0b0be0f57f56…`) через `scripts/refresh_reference_gates.py`. Перепечатка
  только перепрогоняет `evaluate_gate` на закоммиченном `metrics.json`; не
  трогает `metrics.json` и `lineage.json` и не меняет вердикт (mv2 проходит и
  оригинальный, и текущий gate). Это ре-валидация под правомерно изменённый
  gate, а не fail→pass флип: базовый прогон mv2 уже прошёл более строгий
  оригинальный gate.

`artifacts/reference/v1@eval_v1/` — bootstrap-прогон `59ee757cb7a2` и
ожидаемо **не проходит** release gate (см. примечание в
`expected_gate_outcomes.json`): стал релизом #1 только через
`publish --bootstrap`, который обходит gate.

## Косметический проход — перевод комментариев (2026-12-18)

Комментарии в `configs/gate.yaml` и `configs/releases/*.yaml` переведены на
русский в рамках косметического прохода. Это изменение **только комментариев**:
для каждого файла разобранный YAML (`yaml.safe_load`) идентичен предыдущему,
поэтому ни один порог, профиль, проверка, модель, опция или компонент не
изменены. Для `configs/gate.yaml` canonical sha256 разобранного конфига
(`pipeline.validate._canonical_sha256`) не изменился (`0b0be0f5…55610f`), что
доказывает целостность логики gate; поскольку `configs/gate.lock` фиксирует
sha256 **байтов файла** (которые изменились вместе с комментариями), lock
обновлён на новый file-bytes sha (`20be3723…071bc1`) — см. поправку ADR-002.
Файлы `configs/releases/*.yaml` не hash-зафиксированы, поэтому обновление lock
там не требовалось.

## Как проверить

```bash
# Reference-доказательства свежие и совпадают с ожидаемым исходом.
.venv/bin/python -m pytest tests/pipeline/test_reference_gate.py -v

# Перепечатать reference gate-отчёты под текущий gate (без инференса).
.venv/bin/python scripts/refresh_reference_gates.py

# Подтвердить историю версий gate-файла (по содержимому, не по хешам коммитов).
git log --oneline -- configs/gate.yaml
# raw sha256 текущего gate.yaml:
sha256sum configs/gate.yaml | cut -c1-16
# canonical sha256 (разобранный конфиг) — сверить с таблицей выше:
.venv/bin/python -c "import yaml; from pipeline.validate import _canonical_sha256; print(_canonical_sha256(yaml.safe_load(open('configs/gate.yaml'))))"
```
