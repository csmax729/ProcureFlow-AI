# ADR 0002 · Procurement data boundaries

**Status** Implemented with PostgreSQL, Chroma, and RDF/OWL fixtures. The legacy demo retains its process-local data. [Verification record](../implementation-audit.md)

## Context

The workflow needs structured relationships, policy text, live budgets, and interaction rules. Each fact needs a source with the freshness and validation appropriate to its use.

## Decision

| Location | Owns | Application use |
| --- | --- | --- |
| RDF/OWL ontology with SHACL shapes | Classes and stable relationships such as employee-to-department and department-to-approver assignments | Validate graph data with pySHACL and query relationships with SPARQL. Resolve subject identifiers to the transactional identities used for the approval decision |
| Policy corpus and Chroma index | Versioned procurement policy wording and supplier contract excerpts | Retrieve passages using stable document and chunk references. Preserve the source version and quote through explanation and evaluation |
| PostgreSQL | Current supplier status, budget balances, request revisions, approvals and order records | Read current values and perform approval-sensitive writes within a transaction. Persist the identifiers for other evidence used in the decision |
| Application policy and authorization rules | Eligibility thresholds, rules to resolve approval requirements, role and scope enforcement, and execution invariants | Apply versioned rules to trusted evidence and write rule IDs and reasons to the audit trail |
| Prompts and structured output schemas | Extraction, tool proposal, clarification, and explanation format | Validate the model result against typed schemas and constrain read-only tool calls to the approved registry |

## Consequences

Version and validate seed files independently. Check the graph for missing or conflicting relationships. Rebuild the retrieval index from the versioned document corpus so results can be reproduced. Treat missing relationships or inconsistent supplier and identity evidence as a review condition. Review policy changes alongside the documents and deterministic rule tests that support them.
