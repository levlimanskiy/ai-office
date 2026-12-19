# ADR-001 — Выбор модели для intake-пайплайна

**Статус:** Принято (probe + bake-off завершены, 2026-12-16)
**Дата:** 2026-12-16
**Решение приняли:** автор

## Контекст

Локальная модель класса 7B–14B, обслуживаемая Ollama 0.40.19 на одном
RTX 3090 (24 GB), с эксклюзивностью VRAM. Кандидаты: `qwen2.5:14b`,
`gemma4:12b`, `qwen2.5:7b`.

Ограничения, которые определяют выбор:
- **Чистый JSON-вывод** (критерий приёмки): кандидат, который пропускает
  thinking-теги или прозу в `message.content`, отбрасывается. Источник: probe
  (`artifacts/reference/schema_probe.json`).
- **Принуждение декодером**: какие из `enum` / `pattern` /
  `additionalProperties:false` Ollama-декодер реально принуждает.
- **chars/token**: пересчитывает входной бюджет при `num_ctx` 4096.
- **Качество на dev** (bake-off): `routing_macro_f1` (основная),
  `extraction_micro_f1`, `final_schema_valid_rate`, `latency_p50_s` — всё из
  `artifacts/runs/*/metrics.json` и MLflow `intake-model-selection`.

## Решение

**Выбранная модель:** `qwen2.5:14b` (дайджест `7cdf5a0187d5…`)

**Второй:** `qwen2.5:7b` (дайджест `845dbda0ea48…`)

**Отброшена:** `gemma4:12b` — причина: `pure_json: false` в probe
(`message.content` был пустым; `pattern`-probe errored). Критерий приёмки
отбрасывает любого кандидата, который не выдаёт чистый JSON.

## Сравнение (из bake-off, `dev_v1`, baseline-пайплайн, seed 42, temp 0)

| model | routing_macro_f1 | extraction_micro_f1 | final_schema_valid | critical_field_acc | latency_p50_s | invalid_review_recall |
|---|---|---|---|---|---|---|
| **qwen2.5:14b** | 0.0627 | **0.2562** | **0.275** | **6/36** | 1.85 | **1.0** |
| qwen2.5:7b | 0.0804 | 0.0284 | 0.125 | 1/36 | 1.10 | 0.75 |
| gemma4:12b (dropped) | 0.1583 | 0.2427 | 0.275 | 7/36 | 1.33 | 0.75 |

*Числа скопированы из `artifacts/runs/<key>/metrics.json`. MLflow run ids:
14b `ead99c9a…`, 7b `50f437e3…`, gemma `9102d08a…` (эксперимент
`intake-model-selection`). Ни одно число в этой таблице не оценено.*

**Почему 14b, а не 7b.** 14b строго лучше по метрикам, которые важны для
рабочего экстрактора: extraction micro-F1 (0.256 vs 0.028), валидность схемы
(0.275 vs 0.125), точность критических полей (6/36 vs 1/36) и recall
invalid-review (1.0 vs 0.75). 7b чуть впереди по routing macro-F1 (0.080 vs
0.063) и латентности (1.10 s vs 1.85 s), но роутер, который не может надёжно
извлекать поля или выдавать валидную схему, бесполезен; разрыв по routing
небольшой, и оба слабы (см. ниже). Поэтому 14b — лучшая база для V2-пайплайна.

## Ключевой вывод: декодер НЕ принуждает `pattern` внутри `anyOf`

Probe проверил **плоский** `pattern` (`^[0-9]{4}$`) — принуждается на обеих
Qwen-моделях. Но реальная схема `LLMOutputV1` оборачивает каждое nullable-поле
(`document_date`, `deadline_date`, `total_amount`, `sender_inn`) в
`anyOf: [{pattern, type: string}, {type: null}]`. Bake-off показывает
`final_schema_valid_rate` всего 0.275 (14b) / 0.125 (7b) — т.е. ~72–88%
выводов не проходят валидацию Pydantic, хотя `message.content` — чистый JSON.

Это согласуется с конвертером JSON-schema→GBNF в llama.cpp, который
**тихо пропускает неподдерживаемые фичи** и документирует, что «нельзя
смешивать `properties` с `anyOf`/`oneOf` в одном типе» (ggml-org/llama.cpp
`grammars/README.md`, issue #7703). Наиболее вероятный режим отказа: модель
выдаёт значения в российском формате (`15.11.2026`, `45 900,00`), которые
грамматика не ограничивает, и Pydantic их отклоняет.

**Это проблема структуры схемы, а не качества модели.** Это значит:
1. Низкий `final_schema_valid_rate` baseline — ожидаем и мало различает модели.
2. **V2-пайплайн не должен полагаться на декодер для этих полей** — ему нужен
   repair-шаг + post-validation и/или **более плоская схема** (nullable-поля как
   non-nullable строки с sentinel, или `null` обрабатывается в post-processing).
3. В `scripts/probe_ollama_schema.py` добавлен probe-тест для структуры
   `anyOf`+`pattern` (`anyof_pattern_enforced`), чтобы подтвердить это
   definitively при необходимости.

## Примечание по VRAM (предостережение об измерении)

`vram_peak_gb` в bake-off-прогонах **кумулятивен, не сопоставим**: Ollama
держит ранее загруженные модели (`keep_alive`), поэтому прогон 14b (первый)
показывает 9.4 GB, прогон gemma (второй) 17.8 GB, и прогон 7b (третий) 22.4 GB
— каждый включает предыдущие модели, всё ещё в памяти. Только цифра 14b
(9.4 GB) — чистый footprint одной модели. Не используйте VRAM-цифры 7b/gemma
для sizing.

## Последствия

- `configs/releases/v1-baseline.yaml` → `model.name` установлен в `qwen2.5:14b`.
- Входной бюджет: обе Qwen-модели показывают ~1.24 chars/token (probe), поэтому
  при `num_ctx` 4096 входной бюджет далеко выше максимума dev-набора (285
  символов); `max_input_chars` в 4500 в release-конфиге безопасен.
- V2-пайплайн построен так, чтобы **не зависеть от принуждения `pattern`
  декодером** для nullable-полей (repair + post-validation + более плоская схема).
- `gemma4:12b` исключена из всех дальнейших этапов.
