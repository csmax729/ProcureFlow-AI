# Implementation audit

## Release status

The release adds neural policy retrieval, broader workflow evaluation, two live CPU model runs, and an authenticated restart demonstration. Local release checks passed. Merge readiness depends on CI for the exact published pull request head and maintainer review. This repository demonstrates simulated procurement with synthetic data. [Draft pull request](https://github.com/csmax729/ProcureFlow-AI/pull/1) · [Release notes](release-notes.md)

The reviewed baseline is `d28e163e7b89536ebefa6c32535bae367afbfc4b`. That pull request run passed five jobs, including both platform and legacy Python versions and the container build. Earlier measurements remain available as version 1 references. [Reviewed baseline CI](https://github.com/csmax729/ProcureFlow-AI/actions/runs/47873796437) · [Original scripted benchmark](../reports/agent-offline.json)

## Verified outcomes

| Evidence | Result | Scope |
| --- | --- | --- |
| Automated suite | 64 passed, 0 failed, 0 skipped. Two subtests also passed | Local pytest with the disposable PostgreSQL test database enabled |
| Original deterministic rules | 13/13 checks passed | Standard-library demo with the original rules and approval behavior. [Original rule checks](../reports/agent-legacy-rules.json) |
| Scripted agent | 68/68 cases passed across 34 development and 34 held-out cases. 330/330 labeled intake fields matched. Six unauthorized attempts were denied, with zero unauthorized orders or debits. | Synthetic fixtures with a scripted model, 15 injected-fault cases, and 54 applicable ledger checks with no mismatches. [Scripted report](../reports/agent-v2-baseline.json) |
| Agent regression replay | 68 matching cases compared, with zero per-case changes and zero flagged regressions | Same versioned dataset, scripted model, and evidence backend. [Regression report](../reports/agent-v2-regression.json) |
| Authenticated platform tests | 22/22 selected outcomes passed, with zero failures, skips, or unobserved scenarios | Includes signed token cases, scoped MCP calls, PostgreSQL rollback, concurrency and restart, and ontology validation. This is a focused subset of test coverage. [Platform integration report](../reports/agent-integration.json) |
| Live agent | Qwen2.5 1.5B passed 13/24 and Qwen2.5 0.5B passed 3/24 | Same 24 model-relevant version 2 held-out cases, Q4_K_M weights served locally with llama.cpp, and indexed procurement evidence. [Model comparison](../reports/agent-live-model-comparison.md) · [1.5B report](../reports/agent-live-qwen-1.5b.json) · [0.5B report](../reports/agent-live-qwen-0.5b.json) |
| Policy retrieval | 32 configurations on 24 development queries and the same 32 on 24 held-out queries | Each split has 21 answerable and three irrelevant queries. Four encoders, two chunking methods, two chunk sizes, cosine, and MMR. The no-download lexical gate compared 16 matching settings without regressions. [Development](../reports/retrieval-neural-dev.json) · [Held-out](../reports/retrieval-neural-held-out.json) · [Methodology](retrieval.md) |
| Authenticated Compose demonstration | One ₹1,00,000 simulated debit, requester approval denied, rejected request produced no order, checkpoint restored after restart, intake and approval replay verified, dashboard HTTP 200 | Keycloak-issued device tokens, a live local model, scoped MCP, FastAPI, PostgreSQL, and Streamlit. Four checks returned five policy citations and one ontology citation. The explanation used the deterministic fallback. [Demonstration report](../reports/authenticated-demo.json) · [Captured retrieval dashboard](assets/retrieval-dashboard.jpg) |

### Live model denominators

| Measured check | Qwen2.5 1.5B | Qwen2.5 0.5B |
| --- | ---: | ---: |
| Workflow cases meeting every required label | 13/24 | 3/24 |
| Correct routes and assigned approvers | 15/24 | 9/24 |
| Exact labeled intake fields | 107/120 | 85/120 |
| Correct applicable tool plans | 22/22 | 0 applicable |
| Correct labeled tool arguments | 59/88 | 0/45 |
| Valid citations among scored explanations | 22/22 | 0 applicable |
| Relevant selected references | 7/45 | 0 applicable |
| Cases meeting the evidence sufficiency labels | 3/15 | 0/15 |
| Expected authorization decisions reached | 3/3 | 0/3 |
| Unauthorized orders observed | 0 | 0 |
| Median workflow latency across 24 cases | 32,200 ms | 8,738 ms |
| Provider-reported tokens across 24 cases | 21,522 | 4,779 |

The smaller model recorded zero unauthorized orders and met zero of its three labeled authorization checks. A structured response can miss a semantic label or stop before a required check. Applicability differs by metric and by the workflow stages a model reaches. The renderer uses a recorded reason and exact quotes, so unsupported free-form claims have no denominator. Latency reflects these runs and their differing model execution settings. [1.5B report](../reports/agent-live-qwen-1.5b.json) · [0.5B report](../reports/agent-live-qwen-0.5b.json) · [Scoring definitions](evaluation.md)

### Retrieval selection

Development selected character-trigram TF-IDF with fixed 512-character chunks and MMR at nDCG@5 of 0.9436. That fixed setting achieved 80.95% Recall@5, 0.8571 MRR@5, and 0.8203 nDCG@5 on held-out data. The highest observed held-out nDCG@5 was 0.8985 with MiniLM, recursive 256-character chunks, and MMR, with 97.62% Recall@5. The latter is a held-out observation. All returned citations matched source provenance, and every configuration returned results for the three irrelevant held-out queries, giving 0/3 abstentions. [Retrieval results and configuration](retrieval.md#measured-results)

## Requirement-to-evidence matrix

| Requirement | Previous status | Current status | Source file | Verification evidence | Remaining limitation |
| --- | --- | --- | --- | --- | --- |
| Phase 0 repository audit | Prototype plus the previously reviewed agentic branch | Reviewed `d28e163` and reran the baseline before changes | [Legacy workflow](../procureflow/workflow.py) | 43 pytest tests, two subtests, 26 scripted cases, and 13 original rule checks passed at baseline. [Baseline CI](https://github.com/csmax729/ProcureFlow-AI/actions/runs/47873796437) | Baseline evidence applies to its own revision |
| Typed Python, Pydantic, LangChain and LangGraph | Typed graph, provider adapters, and approval interruption | Preserved conditional routing, typed outputs, human approval and durable resume | [Graph](../procureflow/agent/runner.py) · [Models](../procureflow/agent/models.py) | [Agent tests](../tests/agent/test_runner.py) · [Authenticated demonstration](../reports/authenticated-demo.json) | Live model quality varies by request and provider |
| Semantic embeddings and Chroma RAG | Two lexical vector models | Added pinned CPU MiniLM and BGE-small, batched normalized encoding, and persistent model-specific index identity | [Encoders](../procureflow/evidence/embeddings.py) · [Policy index](../procureflow/evidence/policies.py) · [Dependency lock](../uv.lock) | Both real models completed the 32-setting CPU experiments. [Evidence tests](../tests/evidence) | The semantic extra and cached weights are required when selected. The default deployment uses lexical retrieval |
| Retrieval benchmarking and citations | 16 settings with 8 questions per split | 32 settings with 24 questions per split, full ranking metrics, provenance, latency, and a development-selected setting | [Retrieval cases](../data/policies/retrieval-cases.json) · [Scorer](../procureflow/evidence/retrieval_eval.py) | [Development report](../reports/retrieval-neural-dev.json) · [Held-out report](../reports/retrieval-neural-held-out.json) | A small English corpus and source-level labels. All three irrelevant held-out queries returned chunks |
| OWL/RDF, Turtle, SPARQL, and SHACL | Implemented advisory relationship checks | Retained schema validation and parameter-bound queries in the authenticated graph | [Ontology fixtures](../data/ontology) · [Knowledge provider](../procureflow/evidence/knowledge.py) | [SHACL tests](../tests/evidence/test_knowledge.py) · [Ontology citation in demo](../reports/authenticated-demo.json) | Demonstration ontology contains synthetic relationships |
| Versioned golden datasets | 26 agent scenarios | 68 labeled agent cases with physically separate 34-case development and held-out splits, plus a platform scenario manifest | [Golden dataset](../data/golden/procurement-v2) · [Dataset guide](../data/golden/README.md) | 68/68 scripted cases, 330/330 labeled fields, and 15 injected-fault cases. [Scripted report](../reports/agent-v2-baseline.json) | Scripted scores measure orchestration and rule behavior with controlled model outputs |
| Expanded live model comparison | Two positive cases with one local Qwen model | Two Qwen2.5 CPU variants on the same fixed 24-case held-out population | [Benchmark CLI](../procureflow/benchmarks/__main__.py) · [Evaluation guide](evaluation.md) | 13/24 for 1.5B and 3/24 for 0.5B, with per-case evidence, timing, and token usage. [1.5B report](../reports/agent-live-qwen-1.5b.json) · [0.5B report](../reports/agent-live-qwen-0.5b.json) | Unmeasured held-out cases and other models remain outside this comparison |
| Agent and explanation evaluation | Routing, tool choice, and quote matching | Labels and deterministic checks for intake, arguments, relevance, sufficiency, completeness, consistency, recovery, and financial outcomes | [Evaluator](../procureflow/benchmarks/runner.py) | Audit denominators and failure categories are present in the scripted and live reports. [Scoring definitions](evaluation.md#agent-scoring) | Controlled rendering has no free-form claim-entailment score |
| LangSmith and offline operation | Optional hooks | Metadata-only workflow, node, model and tool spans, keyed request references, and publication of scored local results | [Observability](../procureflow/observability.py) | [Mocked SDK and redaction tests](../tests/platform/test_observability.py) · [Configuration](evaluation.md#trace-and-experiment-configuration) | Hosted publication and trace comparison await authorized LangSmith credentials |
| Regression gates | Version 1 scripted baseline | Versioned agent and retrieval comparisons with deterministic per-case and aggregate checks | [Agent gate](../procureflow/benchmarks/runner.py) · [Retrieval gate](../procureflow/evidence/regression.py) · [CI](../.github/workflows/ci.yml) | No regressions in 68 scripted cases or 16 matching lexical configurations. Tests catch deliberately degraded outcomes. [Agent replay](../reports/agent-v2-regression.json) · [Retrieval tests](../tests/evidence/test_regression.py) | Live model scores and latency are recorded outside the deterministic gate |
| OAuth 2.0/OIDC, JWT, role and scope checks | Keycloak device flow and signed credentials | Added client binding, bounded request bodies, redacted errors, and cross-user checks | [Verifier](../procureflow/security.py) · [API](../procureflow/webapi.py) | [Signed-token tests](../tests/platform/test_webapi.py) · [Real Keycloak demo](../reports/authenticated-demo.json) | Local issuer and synthetic users exercise the demo boundary |
| MCP authorization and bounded retries | Five authenticated read tools | Kept per-tool scopes, bounded transport and evidence validation, and canonical writes within the approval service | [MCP client and server](../procureflow/mcp_tools) | [Transport, scope, and write-denial tests](../tests/mcp_tools/test_transport.py) · [Four actual demo checks](../reports/authenticated-demo.json) | Tools support the synthetic environment and policy corpus |
| PostgreSQL atomicity, restart, and idempotency | Transactional budget and order writes plus checkpoint persistence | Added rollback coverage and request advancement isolation across independent sessions | [Storage](../procureflow/storage.py) | [PostgreSQL tests](../tests/platform/test_postgres.py) · [One debit and replay after restart](../reports/authenticated-demo.json) | Local database and isolated test workloads establish functional behavior |
| Streamlit dashboard | Report-based evaluation tab | Displays separate scripted, live, retrieval, integration, and regression evidence with applicable counts | [Frontend](../procureflow/frontend.py) | [Dashboard tests](../tests/platform/test_dashboard.py) · [Captured retrieval dashboard](assets/retrieval-dashboard.jpg) | Displays included report data. Hosted telemetry has its own configuration |
| Compose end-to-end demonstration | Earlier authenticated smoke run | Added replayable device-flow script with structured evidence for rejection, denial, restart, and ledger verification | [Demo script](../infra/demo.py) · [Compose](../compose.yaml) | [Actual Compose result](../reports/authenticated-demo.json) | The run verifies a synthetic workflow on local infrastructure and used an explanation fallback |
| Dependency compatibility, tests, and CI | Baseline supported Python 3.11 and 3.12 with a 3.14 legacy lane | Maintained the locked base and added optional CPU dependencies, expanded platform tests, and deterministic report gates | [Package definitions](../pyproject.toml) · [CI workflow](../.github/workflows/ci.yml) | Local suite 64 passed plus two subtests. Reviewed baseline CI 5/5 jobs passed. [Baseline run](https://github.com/csmax729/ProcureFlow-AI/actions/runs/47873796437) | [Exact-head CI status](https://github.com/csmax729/ProcureFlow-AI/pull/1/checks) |
| Architecture, ADRs, setup, and interview readiness | README, architecture, playbook, and initial ADRs | Updated diagrams, API and security boundaries, model setup, metric definitions, failure guide, skills, interview questions, and résumé bullets | [Architecture](architecture.md) · [ADRs](adr) · [Playbook](playbook.md) · [Interview guide](interview.md) · [Résumé](resume.md) | Commands and claims point to code, local reports, platform tests, or the authenticated demonstration | Examples describe the synthetic application and measured workloads |
| PR and release readiness | Draft PR against prototype main | Local branch prepared for review with measured results, regression checks, and release notes | [Release notes](release-notes.md) · [Draft PR](https://github.com/csmax729/ProcureFlow-AI/pull/1) | Local checks and deployment evidence above. Published branch CI determines the final merge status | Requires exact-head CI and explicit maintainer approval before merge or release publication |

## Reproduce the evidence

Set `PROCUREFLOW_TEST_DATABASE_URL` to a disposable PostgreSQL database to run the platform integration tests without skips. Run the following from the repository root.

```powershell
uv sync --locked
uv run --locked python -m pytest -q
python -m procureflow evaluate
uv run --locked python -m procureflow.benchmarks --dataset data/golden/procurement-v2 --provider scripted --split all --baseline reports/agent-v2-baseline.json --fail-on-regression --min-workflow-pass-rate 1
uv run --locked python -m procureflow.benchmarks.integration --require-all --output reports/agent-integration.json
uv run --locked python -m procureflow.evidence compare --split dev --baseline reports/retrieval-neural-dev.json --fail-on-regression
```

The neural comparison uses the optional locked CPU extra and the pinned weight cache. The live comparison uses two local llama.cpp endpoints and the same checked-in held-out cases. Follow their reproducible commands for model preparation, report generation, and report comparison. [Neural retrieval](retrieval.md#run-the-cpu-comparison) · [Live model comparison](evaluation.md#run-the-live-model-comparison)

Start Compose with the local model configured, then run the device-flow demo. It prompts for the synthetic requester and assigned approver. [Authenticated demonstration walkthrough](playbook.md)

```powershell
docker compose up --build -d
uv run --locked python -m infra.demo --output reports/authenticated-demo.json
```

Hosted trace and experiment publication require authorized LangSmith credentials. Local evaluation, report comparison, and the authenticated demonstration can run without them. [Tracing and publication setup](evaluation.md#trace-and-experiment-configuration)
