# ADR 0001 · Deterministic authorization

**Status** Implemented in the local demo and authenticated platform. Role, scope, assignee, replay, and transaction checks are covered by the platform tests. [Verification record](../implementation-audit.md)

## Context

The workflow can accept natural-language requests and explain its decisions using a model. Request text, retrieved policy passages, and model output are inputs to the workflow. An order changes the department budget and requires an accountable human decision.

## Decision

The model may extract structured fields, propose an allowlisted read-only check, and draft an explanation grounded in observed results. The application validates model output, interprets supplier and policy evidence, and evaluates deterministic compliance rules. Missing material inputs route to clarification. Evidence or dependency failures route to a recorded escalation or denial.

Use an assigned, independent approver for human decisions. The authenticated path derives actor identity, roles, and scopes from validated credentials. Match approval to the stored request and require authorized order creation within the transaction that rechecks funds, updates the balance, writes the simulated order, and records the audit event. Protect retries with the stable request ID and unique order reference. A workflow checkpoint saves progress and the review state.

## Consequences

Tool selection and groundedness can be evaluated independently of authorization. New policies and approval paths need deterministic fixtures and tests. The authorization boundary must hold for direct service and tool calls, resumed workflows, concurrent decisions, retries, and rejected requests. Record rule identifiers and decision evidence so a reviewer can trace why the state changed.
