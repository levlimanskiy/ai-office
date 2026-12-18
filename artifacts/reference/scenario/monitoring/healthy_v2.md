# Monitoring summary — 2026-12-17T08:58:57+00:00

- release: `v2-structured`
- window: 60 requests
- **overall: warn**

## Signals

| signal | value | warn | critical | status |
|---|---|---|---|---|
| error_rate | 0.05 | 0.02 | 0.05 | **warn** |
| latency_p95_ratio | 1.177609 | 1.5 | 3.0 | **ok** |
| review_rate_delta_pp | -5.0 | 10.0 | 20.0 | **ok** |
| truncated_or_ungrounded_rate | 0.1 | 0.05 | 0.15 | **warn** |
| context_overflow_rate | 0.0 | 0.0 | 0.02 | **ok** |
| repair_rate | 0.0 | 0.1 | 0.25 | **ok** |
| input_length_psi | 0.201756 | 0.1 | 0.25 | **warn** |
| department_mix_psi | 0.040027 | 0.1 | 0.25 | **ok** |

## Summary

- requests: 20
- error rate: 0.050 (by code: {'text_too_short': 1})
- latency `v2-structured`: p50 1.68s, p95 2.5543s (n=20)
- tokens: mean prompt 2468.89, mean completion 108.63
- review rate: 0.300
- repair rate: 0.000
- truncated_input rate: 0.000
- context_overflow rate: 0.000
- department mix: {'legal': 3, 'sales': 2, 'unknown': 2, 'general_office': 3, 'accounting': 6, 'it_support': 1, 'hr': 1, 'procurement': 1}
- input length (chars): min 32, mean 226.4, p50 235.0, p95 285.4, max 325

