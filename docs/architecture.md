# ProcureFlow AI architecture

## First release

The CLI and loopback HTTP API use the same Python workflow. A structured request supplies a stable request ID, requester, department, supplier, line item, quantity, and whole-rupee unit price. The workflow checks supplier eligibility and budget, selects the authorized approver, and records its decision with policy identifiers. Only a successful approval can create a simulated purchase order and debit the demo budget.

| State | What the workflow does |
| --- | --- |
| `pending_approval` | Saves a compliant request with its assigned approver |
| `rejected` | Records a budget failure or an approver's rejection |
| `escalated` | Records an issue that needs manual review, such as an unapproved supplier |
| `ordered` | Records a simulated order after an authorized approval and budget check |

The service stores request records, order identifiers, budget balances, and audit events within the running process. The request ID binds retries to the original input. The approval path checks the assigned actor and blocks self-approval. Caller-supplied actor labels model identities for the local demo. A networked deployment requires authenticated identities and persistent, transactional storage.

| Policy reference | Demo rule |
| --- | --- |
| `SUPPLIER-001` | Escalate requests for suppliers outside the approved fixture list |
| `BUDGET-001` | Escalate unknown departments and reject requests that exceed available funds. Recheck funds at approval |
| `APPROVAL-001` | Assign the department manager or finance director based on value. Escalate if the assignment would let the requester approve their own request |

## Target architecture

The proposed architecture uses LangGraph to orchestrate intake, checking, approval, and execution. FastAPI and OAuth 2.0 handle authenticated API access. MCP tools expose supplier, budget, and simulated order operations. The policy retriever supplies citations, and the procurement ontology supports structured relationship checks. A deterministic policy decision and an authorized human approval gate order execution. The evaluation harness runs independently of the live workflow.

![Proposed procurement architecture with policy retrieval, MCP tools, and knowledge graph checks feeding compliance validation and human approval](assets/architecture.svg)

| Information | Proposed location |
| --- | --- |
| Employee department and approver relationships | RDF and OWL ontology, queried through SPARQL and validated with SHACL |
| Policy wording and supplier contract excerpts | Document index for retrieval and citation |
| Supplier eligibility, live budget, approval decisions, and orders | Transactional store, with scoped access through application services and MCP tools |
| Compliance and authorization rules | Deterministic application logic enforced at the action boundary |
| Intake and explanation format | Prompts and structured output validation |

![Proposed knowledge graph connecting a purchase request to an employee, department, supplier, budget, policy, and approver](assets/knowledge-graph.svg)

## Delivery plan

1. **Durable workflow.** Move the workflow to LangGraph with checkpointing. Add FastAPI, a PostgreSQL transaction for budget debit and order creation, scoped MCP tools, and authenticated approvers.
2. **Procurement evidence.** Index synthetic policies with citations. Add RDF, SPARQL, and SHACL checks for employee, department, and approver relationships. Compare chunk size, embedding models, top-k, and reranking on a labeled retrieval set.
3. **Evaluation and demo.** Expand the case set, freeze a held-out split, and track failures by workflow routing, tool behavior, fixture data, retrieval, or LLM output. Add a dashboard populated by runs, with trace links where available.

## Proposed evaluation targets

These figures describe the planned evaluation dashboard. Report measured values with the run date, case counts, and evaluation version when those measurements exist.

| Measure | Illustrative target |
| --- | ---: |
| End-to-end task completion | ≥90% |
| Tool selection accuracy | ≥95% |
| Agent routing accuracy | ≥95% |
| Retrieval recall@5 | ≥90% |
| LLM groundedness pass rate | ≥90% |
| Workflow completion | ≥90% |
| Policy enforcement | 100% |
| Unauthorized executions | 0 |
| Labeled golden cases | Up to 100 planned |

The planned case set covers approval, rejection, insufficient funds, unknown suppliers, unauthorized approval, retries, retrieval quality, and dependency failures. Keep development cases and held-out cases in explicitly labeled splits. Measure retrieval metrics against labeled policy references and use deterministic checks for order creation, budget changes, and policy enforcement.
