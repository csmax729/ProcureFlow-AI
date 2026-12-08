# ProcureFlow AI architecture

## Agentic platform

FastAPI verifies a Keycloak-issued access token and enforces the required scope and role. LangGraph extracts structured purchase fields, chooses allowed evidence tools, evaluates the canonical domain rules, and interrupts for the assigned approver. PostgreSQL persists graph checkpoints and the procurement record. The order and budget debit are written within one database transaction with an audit event.

```mermaid
flowchart TD
    UI[Streamlit or API client] --> API[FastAPI]
    ID[Keycloak OAuth 2.0 and OIDC] --> API
    API --> GRAPH[LangGraph intake and evidence workflow]
    GRAPH --> MODEL[Configured chat model]
    GRAPH --> MCP[Scoped MCP read tools]
    MCP --> DATA[(PostgreSQL procurement data)]
    MCP --> RAG[Chroma policy evidence]
    MCP --> KG[RDFLib and SHACL relationship evidence]
    GRAPH --> RULES[Deterministic workflow rules]
    RULES -->|Eligible| REVIEW[Checkpoint and wait for assignee]
    RULES -->|Rejected or escalated| AUDIT[Record reason and evidence]
    REVIEW -->|Rejection| AUDIT
    REVIEW -->|Authorized approval| ORDER[Transaction creates simulated order and debits budget]
    ORDER --> DATA
    GRAPH --> DATA
    AUDIT --> DATA
```

Supplier eligibility, budget, policy, knowledge, and order status tools are read-only over MCP. A model-selected tool call cannot authorize or write an order. The application checks the assignee and independent approval when the workflow resumes. PostgreSQL protects concurrent decisions and preserves a canonical order if the request is retried across a checkpoint interruption. [Authorization ADR](adr/0001-deterministic-authorization.md)

Offline retrieval loads synthetic Markdown, writes source-revisioned chunks and numerical embeddings to Chroma, and returns verbatim quotes with citation IDs. Exact cosine scoring reads the candidate vectors for the configured model. This makes the small-corpus comparison reproducible and keeps cosine and MMR directly comparable. Query work grows with the number of indexed chunks, so larger corpora would need indexed candidate selection. The ontology reads RDF/XML OWL, Turtle facts, and Turtle SHACL shapes, validates the graph, and resolves a department approver with a bound SPARQL parameter. [Data boundaries ADR](adr/0002-procurement-data-boundaries.md)

The local Compose project runs Streamlit with read-only access to the working directory's `reports` folder. It sends purchase operations to FastAPI using the user's access token. FastAPI obtains a distinct scoped service token for MCP tool calls. The public UI, API, MCP resource, and Keycloak issuer bind to loopback, and PostgreSQL is accessible within the Compose network. [Compose service definitions](../compose.yaml)

## Workflow nodes and resume

```mermaid
flowchart LR
    Start((Start)) --> Intake[intake]
    Intake -->|Missing facts| Clarify[clarify]
    Intake -->|Invalid extraction| End((End))
    Intake -->|Complete| Plan[plan]
    Plan --> Evidence[evidence]
    Evidence -->|Required check fails| End
    Evidence --> Evaluate[evaluate]
    Evaluate -->|Invalid domain input| End
    Evaluate --> Explain[explain]
    Explain -->|Rejected or escalated| End
    Explain -->|Pending approval| Wait[await_approval]
    Wait -->|Verified assignee resumes| Apply[apply_decision]
    Apply --> End
    Clarify --> End
```

The graph covers planning, guarded tool calls, human-in-the-loop interrupt and resume, and a deterministic transactional write. Supplier, budget, and policy checks are required. The model can also select ontology evidence, and MCP validates the graph with SHACL when its knowledge service starts. [Graph nodes](../procureflow/agent/runner.py) · [Security design](security.md)

## Identity, evidence, and data boundaries

```mermaid
sequenceDiagram
    participant User as Requester or assigned approver
    participant OIDC as Keycloak
    participant API as FastAPI and LangGraph
    participant MCP as MCP read tools
    participant DB as PostgreSQL
    User->>OIDC: OAuth device sign-in
    OIDC-->>User: API-audience access token
    User->>API: Submit or decide with bearer token
    API->>OIDC: Verify signature and obtain separate service token
    API->>MCP: Read evidence with scoped MCP-audience token
    MCP-->>API: Supplier, budget, policy and optional ontology evidence
    API->>DB: Save workflow checkpoint
    API->>DB: On authorized approval, recheck budget and atomically write the order
```

```mermaid
flowchart LR
    Request[Demo laptop request] -->|submittedBy| Employee[Demo employee]
    Request -->|usesSupplier| Supplier[Dell]
    Request -->|governedBy| Policy[Independent approval]
    Employee -->|belongsTo| Eng[Engineering]
    Eng -->|hasApprover| Manager[Engineering manager]
    Manager -->|belongsTo| Eng
```

The ontology models these synthetic relationships. The RAG index holds versioned policy text and lexical or neural vectors. Prompts specify extraction and evidence-selection behavior. PostgreSQL holds transactional values and checkpoints. Deterministic rules enforce eligibility and apply the correct approval threshold. [Turtle facts](../data/ontology/procurement.ttl) · [Retrieval configuration](retrieval.md) · [Data boundaries ADR](adr/0002-procurement-data-boundaries.md)

## Legacy local demo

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

## Design references

The initial diagrams supplied with the project brief capture the proposed system and its relationships. The platform design keeps the purchase order transaction inside the application and exposes read-only order status through MCP. Tests and benchmark commands evaluate the workflow outside the request path.

![Proposed procurement architecture with policy retrieval, MCP tools, and knowledge graph checks feeding compliance validation and human approval](assets/architecture.svg)

| Information | Proposed location |
| --- | --- |
| Employee department and approver relationships | RDF and OWL ontology, queried through SPARQL and validated with SHACL |
| Policy wording and supplier contract excerpts | Document index for retrieval and citation |
| Supplier eligibility, live budget, approval decisions, and orders | Transactional store, with scoped access through application services and MCP tools |
| Compliance and authorization rules | Deterministic application logic enforced at the action boundary |
| Intake and explanation format | Prompts and structured output validation |

![Proposed knowledge graph connecting a purchase request to an employee, department, supplier, budget, policy, and approver](assets/knowledge-graph.svg)

The delivery audit links each phase to executable checks and reports, with separate notes for local providers and deployment. [Implementation audit](implementation-audit.md)

## Evaluation evidence

The version-two golden dataset includes separate development and held-out files for routine purchases, ambiguous intake, approval and rejection, dependency failures, concurrency, and replay. A separate integration manifest maps security scenarios to executable tests. The dashboard reads actual reports for deterministic checks, scripted and live model runs, retrieval configurations, and authenticated integration. [Methodology](evaluation.md) · [Measured reports](../reports)
