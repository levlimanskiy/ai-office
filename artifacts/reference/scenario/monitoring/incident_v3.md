# Сводка мониторинга — 2026-12-17T11:54:39+00:00

- релиз: `v2-structured`
- окно: 40 запросов
- **итог: critical**

## Сигналы

| сигнал | значение | warn | critical | статус |
|---|---|---|---|---|
| error_rate | 0.0 | 0.02 | 0.05 | **ok** |
| latency_p95_ratio | 1.343837 | 1.5 | 3.0 | **ok** |
| review_rate_delta_pp | 0.0 | 10.0 | 20.0 | **ok** |
| truncated_or_ungrounded_rate | 0.35 | 0.05 | 0.15 | **critical** |
| context_overflow_rate | 0.0 | 0.0 | 0.02 | **ok** |
| repair_rate | 0.0 | 0.1 | 0.25 | **ok** |
| input_length_psi | 3.796164 | 0.1 | 0.25 | **critical** |
| department_mix_psi | 1.52374 | 0.1 | 0.25 | **critical** |

## Сводка

- запросы: 40
- доля ошибок: 0.000
- latency `v2-structured`: p50 2.104s, p95 2.9148s (n=40)
- токены: средний промпт 2786.38, средний ответ 113.6
- доля review: 0.350
- доля repair: 0.000
- доля truncated_input: 0.000
- доля context_overflow: 0.000
- микс отделов: {'sales': 5, 'procurement': 6, 'legal': 5, 'hr': 5, 'accounting': 10, 'it_support': 5, 'general_office': 4}
- длина входа (символы): min 167, mean 951.0, p50 487.0, p95 2186.6, max 2359
