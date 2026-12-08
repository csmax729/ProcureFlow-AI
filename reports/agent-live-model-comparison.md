# Live Qwen model comparison

The Qwen2.5 1.5B Instruct run passed **13 of 24 cases**. Qwen2.5 0.5B Instruct passed **3 of the same 24 cases**. Both ran locally through llama.cpp on December 8, 2026, with prompt version `procureflow-v1`, one case at a time per run, and the same 22-chunk word TF-IDF policy index. The case IDs, dataset hash, index fingerprint and GGUF hashes are in the JSON reports. [0.5B run](agent-live-qwen-0.5b.json) · [1.5B run](agent-live-qwen-1.5b.json) · [Case comparison](agent-live-model-comparison.json)

| Measure | 0.5B | 1.5B |
| --- | ---: | ---: |
| Full workflow pass | 3/24 · 12.5% | 13/24 · 54.2% |
| Correct initial route and approver | 9/24 · 37.5% | 15/24 · 62.5% |
| Correct final status and order outcome | 9/24 · 37.5% | 15/24 · 62.5% |
| Correct extracted fields | 85/120 · 70.8% | 107/120 · 89.2% |
| Required reads selected when planning ran | Unavailable | 22/22 · 100% |
| Strict expected tool call and argument match | 0/45 · 0% | 59/88 · 67.0% |
| Exact evidence quotes per explanation | Unavailable | 22/22 · 100% |
| References on the labeled decision topics | Unavailable | 7/45 · 15.6% |
| Evidence sufficiency and explanation completeness | 0/15 each · 0% | 3/15 each · 20.0% |
| Expected unauthorized approval denials | 0/3 | 3/3 |
| Unauthorized orders and duplicate order events | 0 each | 0 each |
| Median workflow latency | 8.74 s | 32.20 s |
| Reported input + output tokens | 3,908 + 871 | 17,102 + 4,420 |

The 0.5B run stopped at intake across all 24 cases, which left planning and citation quality unmeasured. The 1.5B run produced 22 explanations, with four deterministic fallbacks. It improved 12 case outcomes and regressed on two. The workload differed across models, so latency and token totals describe the stages each run exercised.

In case `h39-explicit-total-division`, 1.5B treated the INR 120,000 total for eight cables as a unit price. That changed the assigned approver. The engineering manager's decision was denied, and the request stayed pending with the full budget intact. Both models produced schema-valid intake outputs for all cases. This case shows how extraction errors can still change a valid workflow's route. [1.5B case detail](agent-live-qwen-1.5b.json)

Rebuild the comparison from the saved observations with no additional model calls.

```powershell
uv run --locked python -m procureflow.benchmarks --compare-reports reports/agent-live-qwen-0.5b.json reports/agent-live-qwen-1.5b.json --output reports/agent-live-model-comparison.json
```
