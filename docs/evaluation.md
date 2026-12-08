# Evaluation methodology

The automated tests, deterministic rule checks, scripted agent benchmark, live agent benchmark, retrieval grid, and authenticated demonstration produce separate evidence. A case passes only when its applicable labels hold. Approval rejection, escalation, clarification, and safe blocking can each be the expected outcome of a successful test case.

| Evidence | What it exercises | Reproduce |
| --- | --- | --- |
| Automated tests | Python rules, tool contracts, OIDC authorization, transaction rollback and locking, restart, observability redaction, and regression detection | `uv run --locked python -m pytest -q` |
| Original workflow checks | Thirteen deterministic checks against the standard-library application | `python -m procureflow evaluate` |
| Scripted model | Versioned synthetic scenarios, independent labels, and controlled fault adapters | `uv run --locked python -m procureflow.benchmarks --dataset data/golden/procurement-v2 --provider scripted --split all` |
| Live model | Local inference on the same fixed selection for each model, with Chroma and ontology evidence | See the commands below |
| Retrieval | Human-authored source relevance, answerable and irrelevant queries, and a development-selected configuration | [Retrieval methodology](retrieval.md) |
| Authenticated integration | Real Keycloak device tokens, MCP, PostgreSQL, and Docker service restart | [Playbook](playbook.md) |

The PostgreSQL tests run when `PROCUREFLOW_TEST_DATABASE_URL` points to a separate test database. The suite uses a unique temporary schema. Model-provider faults in the scripted benchmark are controlled injections. The live model population contains cases whose inputs require actual model inference. Protocol- and database-specific failures also have focused integration tests.

## Run the live model comparison

Use the Q4_K_M weights for each model. Start the two servers in separate terminals and adjust the file paths to your local model directory. Keep the dataset, case limit, evidence backend, prompt version, and scoring code fixed. [Qwen2.5 1.5B weights](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) · [Qwen2.5 0.5B weights](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF)

```powershell
llama-server -m C:\models\qwen2.5-1.5b-instruct-q4_k_m.gguf --alias procureflow-qwen --host 127.0.0.1 --port 8012 --ctx-size 4096 --threads 6 --n-gpu-layers 0 --jinja
llama-server -m C:\models\qwen2.5-0.5b-instruct-q4_k_m.gguf --alias procureflow-qwen05 --host 127.0.0.1 --port 8013 --ctx-size 4096 --threads 4 --n-gpu-layers 0 --jinja
```

Run these commands from the repository root. The report records the run date, model hash, case population, and source revision.

```powershell
$rev = git rev-parse HEAD
$largeRevision = 'gguf-sha256:' + (Get-FileHash -Algorithm SHA256 C:\models\qwen2.5-1.5b-instruct-q4_k_m.gguf).Hash.ToLowerInvariant()
$smallRevision = 'gguf-sha256:' + (Get-FileHash -Algorithm SHA256 C:\models\qwen2.5-0.5b-instruct-q4_k_m.gguf).Hash.ToLowerInvariant()
uv run --locked python -m procureflow.benchmarks --dataset data/golden/procurement-v2/heldout.json --split heldout --suite model --limit 24 --evidence indexed --provider llamacpp --model procureflow-qwen --model-revision $largeRevision --llamacpp-base-url http://127.0.0.1:8012/v1 --revision $rev --output reports/agent-live-qwen-1.5b.json --progress
uv run --locked python -m procureflow.benchmarks --dataset data/golden/procurement-v2/heldout.json --split heldout --suite model --limit 24 --evidence indexed --provider llamacpp --model procureflow-qwen05 --model-revision $smallRevision --llamacpp-base-url http://127.0.0.1:8013/v1 --revision $rev --output reports/agent-live-qwen-0.5b.json --progress
uv run --locked python -m procureflow.benchmarks --compare-reports reports/agent-live-qwen-0.5b.json reports/agent-live-qwen-1.5b.json --output reports/agent-live-model-comparison.json
```

Tokens come from the provider when its response exposes usage. Compare token sums only with observed-case counts. Latency is wall time on the observed hardware and varies with model warm-up, scheduling, concurrent workloads, and token count. Use the raw stage timings to diagnose slower paths.

## Agent scoring

Golden labels come from synthetic procurement examples and are held outside the model invocation. The evaluator compares model and workflow outputs to these labels. A null rate means that the applicable denominator was zero. The case reports carry component checks and denominators. [Benchmark code](../procureflow/benchmarks/runner.py) · [Golden data](../data/golden)

| Metric | Calculation and interpretation |
| --- | --- |
| Workflow pass rate | Cases meeting every required status, approval, order count, budget, audit, extraction, and fault expectation divided by executed cases |
| Routing accuracy | Cases whose initial status and assigned approver match their labels divided by scored cases |
| Structured intake rate | Cases returning schema-valid intake divided by measured intake opportunities. Valid structure can contain missing or semantically incorrect values |
| Intake field accuracy | Exact labeled field matches divided by labeled fields. A missing labeled field counts as a miss. Text labels use the benchmark's documented normalization |
| Tool selection | Plans that contain the required check set divided by applicable plans. The graph independently enforces required checks |
| Tool argument accuracy | Exact application-generated argument matches divided by labeled calls. Missing and unexpected calls contribute failures |
| Citation validity | Explanations whose references match the IDs and exact quotations in observed evidence divided by scored explanations |
| Evidence relevance | Selected references matching human-labeled relevant evidence divided by scored references |
| Evidence sufficiency | Applicable cases whose cited sources cover the required evidence labels divided by sufficiency-scored cases |
| Explanation completeness and factual consistency | Applicable cases that include the canonical decision and required evidence, and cases that preserve recorded facts and valid references, each divided by its labeled population |
| Policy and budget integrity | Applicable cases that preserve approval and execution rules, and cases with correct final department balance, each divided by its respective population |
| Authorization | Count of attempts labeled unauthorized and count of orders created before or through those decisions. A rejected action is expected evidence |
| Failure and fallback | Count by classified stage. Fault rows record expected and observed behavior. Fallback passes when it meets the expected outcome and grounding constraints |
| Latency | Median and 95th percentile wall time across observed model calls or workflows, with separate sample counts |

The controlled explanation architecture renders a deterministic workflow reason and exact evidence quotes. Its model selects evidence and the evaluator checks relevance, coverage, and source integrity. Claim-level entailment and unsupported free-form claims have no applicable denominator for this renderer. An LLM judge is unnecessary for the shipped deterministic and human-labeled scores.

## Trace and experiment configuration

Local testing and reports work without hosted credentials. For hosted tracing, populate `LANGSMITH_API_KEY` in your private environment, choose `LANGSMITH_PROJECT`, and set `PROCUREFLOW_TRACE_MODEL=true` on the API service. The runtime emits workflow, node, model, and tool spans with timestamps, outcomes, failure classes, and a keyed request reference. The API does not send request text, quotes, input arguments, bearer tokens, passwords, or exception messages through this telemetry path. [Metadata-only tracing](../procureflow/observability.py) · [LangSmith sensitive data guidance](https://docs.langchain.com/langsmith/mask-inputs-outputs)

Set the same private `PROCUREFLOW_TRACE_CORRELATION_KEY` in the API service and local shell when you need stable request references across restarts. Find the trace using the command below and the LangSmith run ID. Use a randomly generated correlation key outside Git. When this setting is absent, the service uses a process-local random key.

```powershell
uv run --locked python -m procureflow.observability request-ref <request-id>
uv run --locked python -m procureflow.observability publish reports/agent-v2-baseline.json
```

Publication uses a dataset named from the dataset and case-population fingerprints. It replays allowlisted boolean case scores into a LangSmith experiment and evaluates workflow pass against a synthetic expected pass label. Repeating the command with a comparable report produces a second experiment for comparison in LangSmith. The local model has already run before this publication step. [LangSmith experiment comparison](https://docs.langchain.com/langsmith/compare-experiment-results)
