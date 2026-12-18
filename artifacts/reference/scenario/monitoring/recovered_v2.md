# Monitoring summary — 2026-12-18T11:19:41+00:00

- release: `v2-structured`
- window: 40 requests
- **overall: critical**

## Signals

| signal | value | warn | critical | status |
|---|---|---|---|---|
| error_rate | 0.0 | 0.02 | 0.05 | **ok** |
| latency_p95_ratio | 1.191026 | 1.5 | 3.0 | **ok** |
| review_rate_delta_pp | -2.5 | 10.0 | 20.0 | **ok** |
| truncated_or_ungrounded_rate | 0.325 | 0.05 | 0.15 | **critical** |
| context_overflow_rate | 0.0 | 0.0 | 0.02 | **ok** |
| repair_rate | 0.0 | 0.1 | 0.25 | **ok** |
| input_length_psi | 3.796164 | 0.1 | 0.25 | **critical** |
| department_mix_psi | 1.52374 | 0.1 | 0.25 | **critical** |

## Summary

- requests: 40
- error rate: 0.000
- latency `v2-structured`: p50 1.901s, p95 2.5834s (n=40)
- tokens: mean prompt 2786.38, mean completion 113.8
- review rate: 0.325
- repair rate: 0.000
- truncated_input rate: 0.000
- context_overflow rate: 0.000
- department mix: {'sales': 5, 'procurement': 6, 'legal': 5, 'hr': 5, 'accounting': 10, 'it_support': 5, 'general_office': 4}
- input length (chars): min 167, mean 951.0, p50 487.0, p95 2186.6, max 2359

