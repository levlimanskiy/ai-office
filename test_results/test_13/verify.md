# Верификация чистого клона (результат)

**Дата:** 2026-12-18
**Чистый клон:** свежий `git clone` в одноразовую директорию, на коммите `2f5601b`
(совпадает с `origin/main`). Нет предсуществующих `.venv`, `mlruns/` или `artifacts/runs/`.

## Что верифицировано (только CPU)

`make setup` (чистый Python 3.12 venv), затем `make ci-local`, который запускает:

- `ruff check .` — чисто
- `scripts/check_no_secrets.py` — чисто
- `pipeline.dataset --verify` — hash-и манифеста OK
- `pytest` — **263 passed**
- `docker build` (`LLM_BACKEND=fake`) — образ собирается
- `scripts/smoke_test.sh` против работающего контейнера — **`SMOKE OK`**

Результат: **PASS** — репозиторий самодостаточен, и команды из README работают как
задокументировано из чистого чекаута.

## Примечания

- `smoke.log` — вывод smoke-теста с fake-бэкендом, полученный из свежего
  воспроизведения против собранного образа чистого клона (сервис корректно отдаёт
  `v3-fast` mv4 из закоммиченного `releases/current.json`). Smoke-тест детерминирован,
  так что это репрезентативно для прогона.
- Сервис читает свой релиз из примонтированного `releases/current.json`; с
  `LLM_BACKEND=fake` он возвращает schema-valid, unrouted-результат, так что
  golden-проверка отдела пропускается (по дизайну — см. `scripts/smoke_test.sh`).
- Зависящие от состояния команды (`make rollback`, `make replay`, `make monitor`)
  читают gitignored/локальное состояние (`artifacts/runs/`, `logs/requests.jsonl`)
  и верифицируются в рабочей директории, а не в чистом клоне.
