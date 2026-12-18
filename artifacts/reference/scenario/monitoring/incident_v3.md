# Monitoring summary — 2026-12-17T11:54:39+00:00

- release: `v2-structured`
- window: 40 requests
- **overall: critical**

## Signals

| signal | value | warn | critical | status |
|---|---|---|---|---|
| error_rate | 0.0 | 0.02 | 0.05 | **ok** |
| latency_p95_ratio | 1.343837 | 1.5 | 3.0 | **ok** |
| review_rate_delta_pp | 0.0 | 10.0 | 20.0 | **ok** |
| truncated_or_ungrounded_rate | 0.35 | 0.05 | 0.15 | **critical** |
| context_overflow_rate | 0.0 | 0.0 | 0.02 | **ok** |
| repair_rate | 0.0 | 0.1 | 0.25 | **ok** |
| input_length_psi | 3.796164 | 0.1 | 0.25 | **critical** |
| department_mix_psi | 1.52374 | 0.1 | 0.25 | **critical** |

## Summary

- requests: 40
- error rate: 0.000
- latency `v2-structured`: p50 2.104s, p95 2.9148s (n=40)
- tokens: mean prompt 2786.38, mean completion 113.6
- review rate: 0.350
- repair rate: 0.000
- truncated_input rate: 0.000
- context_overflow rate: 0.000
- department mix: {'sales': 5, 'procurement': 6, 'legal': 5, 'hr': 5, 'accounting': 10, 'it_support': 5, 'general_office': 4}
- input length (chars): min 167, mean 951.0, p50 487.0, p95 2186.6, max 2359

