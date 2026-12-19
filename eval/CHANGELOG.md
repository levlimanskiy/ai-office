# eval/ CHANGELOG

Правило заморозки: после тега `gate-v1-frozen` никаких изменений
`eval/eval_v1.jsonl` или любой gold-метки без записи здесь и новой версии набора.

## v2 — 2026-12-17 — post-incident (INC-001)

- **`eval_v2.jsonl` (26 записей)** = замороженный `eval_v1` (20, без изменений) + 6
  длинных/шумных кейсов, добавленных postmortem INC-001: 3 `long_tail` (страницы
  приложений, ключевые факты вынесены в хвост, 1.5–1.8k символов) и 3 `noisy_ocr`
  (агрессивная деградация OCR). Gold-метки унаследованы из чистого источника,
  поэтому набор размечен по построению.
- **`drift_v1.jsonl` (40 записей)** — сценарный набор drift-replay:
  16 `long_tail` + 16 `noisy_ocr` + 8 `new_template` (цепочки `Fwd:`/`Re:`).
  Сценарный набор, а не замороженный release-набор.
- Оба генерируются детерминированно через `scripts/make_drift_set.py --seed 11`
  (отслеживаются под `manifest.json → scenario_sets`, **не** под `files`, поэтому
  `pipeline.dataset --verify` — который проверяет только замороженные `FILES` —
  не затрагивается и остаётся зелёным).
- **Изменение gate:** `configs/gate.yaml` `release`-профиль получает
  **опциональную** проверку `routing_macro_f1_long >= 0.50` (length-sliced
  routing macro-F1 по кейсам ≥ 800 символов,
  `pipeline.metrics.routing_metrics_long`). Опциональная = применяется только
  когда в наборе есть long-кейсы; пропускается для наборов только с короткими,
  как `eval_v1` (поэтому замороженный reference `v2@eval_v1` всё ещё проходит).
  `scripts/refresh_reference_gates.py` перепечатывает закоммиченные reference
  `gate_report.json` под новый gate-конфиг.
- **Ожидаемый исход (live):** `v3-fast` на `eval_v2` → `validate` не проходит
  проверку `routing_macro_f1_long` → `publish` пропущен (заблокированный прогон).
  Reference `v3@eval_v2` добавляется в `expected_gate_outcomes.json` после live-прогона.

## v1 — 2026-12-16 — тег `gate-v1-frozen`

- Создан `eval_v1` (20 записей: 8 нормальных, 2 noisy-OCR, 5 boundary, 3 invalid,
  2 adversarial). **Автор прочитал и утвердил (2026-12-16).**
- Созданы `dev_v1` (40 записей, зеркалит eval_v1 ×2) и `handwritten.jsonl`
  (10 рукописных boundary/invalid/adversarial-кейсов, встроены дословно в eval_v1).
- `manifest.json`: sha256 + число записей на файл.
- `rubric.md`: детерминированные правила скоринга (единый источник правды для метрик).
- Целостность: `make verify-data` (pipeline/dataset.py) — ids, enums, INN checksums,
  gold grounding, хеши манифеста, состав. Всё зелёное на момент заморозки.
