# Implementation audit

## Phase 0 baseline

The starting point is commit `1f6e4c78d0bc13da086c8c42df42ffebe802fc41` on `main`. The project is a dependency-free Python demo with synthetic suppliers, budgets, and actor labels. The baseline audit records what that commit demonstrates. The delivery matrix describes the evidence each later phase needs.

| Check | Baseline evidence |
| --- | --- |
| Workflow | Structured input routes to supplier escalation, budget rejection, or an assigned independent approver. Only an eligible, approved request creates a simulated order. [Workflow implementation](https://github.com/csmax729/ProcureFlow-AI/blob/1f6e4c78d0bc13da086c8c42df42ffebe802fc41/procureflow/workflow.py) |
| Budget and replay | A process-local lock protects decisions. Approval rechecks funds before charging the budget. Replayed submissions and decisions preserve the request and order. [Workflow tests](https://github.com/csmax729/ProcureFlow-AI/blob/1f6e4c78d0bc13da086c8c42df42ffebe802fc41/tests/test_workflow.py) |
| HTTP | Loopback JSON endpoints cover health, submission, polling, and decision recording. Caller-supplied actor labels simulate identity. [API implementation](https://github.com/csmax729/ProcureFlow-AI/blob/1f6e4c78d0bc13da086c8c42df42ffebe802fc41/procureflow/api.py) · [API tests](https://github.com/csmax729/ProcureFlow-AI/blob/1f6e4c78d0bc13da086c8c42df42ffebe802fc41/tests/test_api.py) |
| Local verification | All 7 tests passed on Windows with Python 3.14.4 when the test process had loopback access. The default sandbox blocked both HTTP integration tests at the TCP connection with `WinError 10013`. The local evaluator passed 13 of 13 checks and observed zero unauthorized orders across one attempted unauthorized approval. [Evaluator](https://github.com/csmax729/ProcureFlow-AI/blob/1f6e4c78d0bc13da086c8c42df42ffebe802fc41/procureflow/evaluation.py) |
| CI | The baseline push passed the test and evaluation steps on Linux with Python 3.11 and 3.14. [GitHub Actions run](https://github.com/csmax729/ProcureFlow-AI/actions/runs/47162509216) |
| Architecture references | The plan identifies the baseline demo, the proposed components, and the illustrative evaluation targets. [Architecture and diagrams](https://github.com/csmax729/ProcureFlow-AI/blob/1f6e4c78d0bc13da086c8c42df42ffebe802fc41/docs/architecture.md) |

### Behavior to preserve

- A request keeps a stable ID. An identical replay returns its current record, while a changed payload with the same ID returns a conflict.
- A purchase at or above ₹5,00,000 routes to the finance director. Lower-value requests route to the department manager. An unapproved supplier or an assignment that would allow self-approval routes to escalation.
- Only the assigned independent approver can decide a pending request. Human rejection is terminal and creates no order.
- Approval rechecks the current budget. Concurrent eligible requests may compete for the same funds, and total charges stay within the available budget. The order, budget change, and execution audit event each occur once.
- The existing CLI commands and structured request path provide regression entry points while new routes are added. The upgraded runtime targets Python 3.11 and 3.12. The legacy lane also checks Python 3.14.

The baseline keeps state in memory and models identity through synthetic actor labels. The upgrade needs authenticated principals, durable checkpoints, and transactional authorization evidence before the HTTP path can serve authenticated users.

## Requirement-to-evidence matrix

Phase 0 establishes the baseline. Phase 1 establishes typed LangGraph and LLM workflows. Phase 2 adds authenticated, persistent operations and MCP. Phase 3 adds policy retrieval and ontology validation. Phase 4 adds the evaluation and dashboard. Phase 5 packages and audits delivery.

| # | Requirement | Phase | Baseline coverage | Evidence for completion |
| ---: | --- | --- | --- | --- |
| 1 | Python functions, classes, types, and Pydantic | 1 | Typed Python and dataclass validation | Strict Pydantic models and tests for complete and invalid input, preserving the structured contract |
| 2 | LangChain and LangGraph | 1, 2 | Handwritten workflow and approval routing | `StateGraph` with named nodes, conditional edges, checkpointed interrupt and resume, and approval and rejection tests |
| 3 | LLM intake, planning, tool selection, and grounded explanations | 1, 3 | Structured requests and deterministic explanations | Configurable model adapter, typed extraction and clarification outcomes, tool allowlist, and verified citations in grounded explanations |
| 4 | MCP supplier, finance, policy, and procurement tools | 2 | In-process fixture lookups and order creation | Server and client integration proving tool discovery and calls for all four domains, including enforcement of the order boundary |
| 5 | Retries, timeouts, authentication, authorization, and failure handling | 2 | Idempotent requests and decisions in one process | Tests for transient and permanent failures, bounded retry and timeout behavior, verified identity, and replay-safe writes |
| 6 | FastAPI and PostgreSQL transactions | 2 | Loopback standard-library HTTP and memory | FastAPI contract tests and a PostgreSQL run proving rollback, concurrency, persistence across restart, and exactly one order and debit |
| 7 | OAuth 2.0 and OIDC with roles and scopes | 2 | Caller-supplied demo actors | Token issuer, audience, expiry, and signature validation, plus role, scope, and requester/approver separation tests |
| 8 | RAG ingestion, chunking, embeddings, Chroma, citations, and retrieval evaluation | 3 | Static rule identifiers | Synthetic document corpus with stable citations, repeatable index creation, and labeled retrieval checks |
| 9 | Chunking, embedding, and retrieval comparisons | 3, 4 | Planned | Versioned experiment configs with measured result tables for comparable runs, coverage, and latency |
| 10 | RDFLib, OWL, RDF, Turtle, and SPARQL | 3 | Proposed relationship diagram | Versioned ontology and synthetic Turtle data with executable SPARQL relationship queries |
| 11 | SHACL validation with pySHACL | 3 | Planned | Shapes and tests that validate a conforming graph and identify specific violations in invalid data |
| 12 | ADRs for ontology, retrieval, prompts, and transactional data | 0, 3 | High-level storage table in the architecture | ADRs with ownership, trade-offs, and links to the implementation and tests that enforce those boundaries |
| 13 | Pytest unit, integration, security, and regression tests | 1–5 | Seven unittest cases, including two HTTP cases | Repeatable pytest suites across all four categories, with the baseline checks preserved |
| 14 | Versioned golden dataset with development and held-out splits | 4 | Thirteen checks embedded in a Python runner | Versioned cases with expected outputs, stable IDs, and disjoint splits covering success, failure, and edge cases |
| 15 | Routing, tool, retrieval, and LLM evaluation | 4 | Two routing checks and a deterministic order flow | Scorers with documented denominators, actual results, and distinct measurements for each component |
| 16 | LangSmith and offline evaluation | 4 | Offline deterministic runner | Offline report generation with trace integration tested separately and live LangSmith evidence when configured |
| 17 | Regressions across agent, prompt, and model changes | 4, 5 | Baseline behavior checks | Versioned run manifests, comparable results, and a CI gate that detects a known regression |
| 18 | Failure classification | 4 | Expected and actual results | Failure records classify workflow, tool, data, retrieval, and LLM causes and show the event supporting the classification |
| 19 | Streamlit frontend and measured dashboard | 4 | Architecture and illustrative targets | UI walkthrough of submit, approve, and reject, plus dashboard generated from an actual evaluated report |
| 20 | Docker Compose and GitHub Actions | 5 | CI on Python 3.11 and 3.14 | Compose startup and service checks plus a workflow run proving the upgrade quality gates on the runtime matrix |
| 21 | Skill and task map, archetypes, playbook, diagrams, and README | 0–5 | README and two target architecture diagrams | Verified walkthroughs, a capability-to-code map, representative scenarios, and updated architecture and setup documentation |

During delivery, each phase records the commands run, the version or commit tested, and the result. Keep local simulation, integration exercises, and live-provider evidence identifiable by their execution environments.

## Implementation evidence

| Phase | Verified evidence | Scope of verification |
| --- | --- | --- |
| 1 · Typed agent and approval workflow | The graph tests cover checkpoint interruption, resume, rejected decisions, missing inputs, failed checks, allowlisted tool calls, and exact retries. A local llama.cpp run with Qwen2.5 1.5B Q4_K_M processed the 20-laptop request, cited model evidence, denied requester self-approval, accepted the finance director's decision, and preserved the order on retry. [Agent tests](../tests/agent/test_runner.py) | The live model test used the standalone workflow with local evidence. |
| 2 · Authenticated persistence and MCP | The local platform, MCP, and evidence suite passed 25 tests. It exercised signed RSA JWTs, role and scope checks, the MCP SDK over local HTTP, PostgreSQL transaction and retry behavior, and graph resume after replacing the runner. The Keycloak device client registration and scoped MCP service token were also verified against the local issuer. [Platform tests](../tests/platform) · [MCP tests](../tests/mcp_tools) · [Keycloak realm](../infra/keycloak/procureflow-realm.json) | JWT tests use a signed identity fixture. The isolated database and MCP tests cover their service boundaries. |
| 3 · Retrieval and knowledge graph | All 10 evidence tests passed. They cover persisted Chroma index reopening, pinned model selection, verbatim sources, and conforming and malformed ontology data. The actual reports compare 16 configurations at cutoff 5 against 8 development and 8 held-out questions. Held-out Recall@5 ranged from 0.8125 to 1.0 and MRR@5 from 0.8125 to 0.9375. [Evidence tests](../tests/evidence) · [Development report](../reports/retrieval-dev.json) · [Held-out report](../reports/retrieval-held-out.json) | Synthetic policy corpus and lexical vectors. Exact cosine scoring reads the indexed model partition from Chroma. |
| 4 · Evaluation and frontend | The scripted offline run passed 26 of 26 cases across 12 development and 14 held-out cases and recovered 30 of 30 labeled extraction fields. It included seven injected faults and zero orders from three unauthorized approval attempts. A local llama.cpp run passed two held-out purchases, recovered 10 of 10 labeled fields, and produced cited explanations in both. Streamlit presents measured case and failure details. [Offline workflow report](../reports/agent-offline.json) · [Live model sample](../reports/agent-live-sample.json) · [Benchmark code](../procureflow/benchmarks) · [Streamlit interface](../procureflow/frontend.py) | The live benchmark covers routine and high-value approvals with no unauthorized attempts. The scripted run exercises authorization and injected failures with a simulated model. |
| 5 · Delivery and CI | Docker Compose built and started Streamlit, Keycloak, PostgreSQL, MCP, and FastAPI. All five services reached healthy status. The first upgrade pull-request run passed both legacy jobs, both platform jobs, and the container build. [Compose configuration](../compose.yaml) · [GitHub Actions run](https://github.com/csmax729/ProcureFlow-AI/actions/runs/47870979817) | Local Docker deployment and the upgrade pull request. |

## Release verification

- The Windows test run passed 43 pytest tests and two subtests with the isolated PostgreSQL service enabled. The seven original unittest cases and all 13 original deterministic checks also passed. The benchmark matched its checked-in offline baseline.
- The full Docker startup exposed an index-migration wait. The service now holds a session-level advisory lock during checkpoint setup, and the PostgreSQL restart test exercises that setup path. Request decisions still use the transaction that records the order and budget debit atomically. [Checkpoint storage](../procureflow/storage.py) · [PostgreSQL tests](../tests/platform/test_postgres.py)
- The Compose smoke test signed in through Keycloak's OAuth device flow and sent a 20-laptop request through Qwen2.5 1.5B via llama.cpp, FastAPI, MCP, and PostgreSQL. The requester and an unassigned approver were denied. The API and MCP also rejected tokens issued for each other's audience. After an API and MCP restart, the finance director resumed the pending request. Approval and intake retries returned the same simulated order, and the budget was charged ₹15,00,000 once. [Keycloak configuration](../infra/keycloak/procureflow-realm.json) · [Request walkthrough](playbook.md)
- Streamlit's test harness rendered the workbench and both the agent and retrieval report formats inside the frontend container. [Streamlit interface](../procureflow/frontend.py)

Benchmark publishing and tracing through LangSmith are available with configured credentials. The shipped reports were generated locally. [Benchmark CLI](../procureflow/benchmarks/__main__.py)
