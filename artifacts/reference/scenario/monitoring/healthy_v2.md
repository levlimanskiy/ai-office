# Сводка мониторинга — 2026-12-17T08:58:57+00:00

- релиз: `v2-structured`
- окно: 60 запросов
- **итог: warn**

## Сигналы

| сигнал | значение | warn | critical | статус |
|---|---|---|---|---|
| error_rate | 0.05 | 0.02 | 0.05 | **warn** |
| latency_p95_ratio | 1.177609 | 1.5 | 3.0 | **ok** |
| review_rate_delta_pp | -5.0 | 10.0 | 20.0 | **ok** |
| truncated_or_ungrounded_rate | 0.1 | 0.05 | 0.15 | **warn** |
| context_overflow_rate | 0.0 | 0.0 | 0.02 | **ok** |
| repair_rate | 0.0 | 0.1 | 0.25 | **ok** |
| input_length_psi | 0.201756 | 0.1 | 0.25 | **warn** |
| department_mix_psi | 0.040027 | 0.1 | 0.25 | **ok** |

## Сводка

- запросы: 20
- доля ошибок: 0.050 (по кодам: {'text_too_short': 1})
- latency `v2-structured`: p50 1.68s, p95 2.5543s (n=20)
- токены: средний промпт 2468.89, средний ответ 108.63
- доля review: 0.300
- доля repair: 0.000
- доля truncated_input: 0.000
- доля context_overflow: 0.000
- микс отделов: {'legal': 3, 'sales': 2, 'unknown': 2, 'general_office': 3, 'accounting': 6, 'it_support': 1, 'hr': 1, 'procurement': 1}
- длина входа (символы): min 32, mean 226.4, p50 235.0, p95 285.4, max 325
