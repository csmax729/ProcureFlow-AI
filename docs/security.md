# Security and reliability design

The application is a synthetic procurement demonstration. All order creation runs through the deterministic approval service. Network-facing endpoints use explicit authentication and scoped authorization. [Deterministic authorization ADR](adr/0001-deterministic-authorization.md)

| Boundary | Enforcement and evidence |
| --- | --- |
| Identity | API and MCP validate RS256 signatures using issuer keys, token dates, issuer, audience, subject, and authorized client. Keycloak issues separate human and machine tokens. [Verifier](../procureflow/security.py) · [Realm configuration](../infra/keycloak/procureflow-realm.json) |
| Authorization | Requester, assigned approver, and auditor roles have operation-specific scopes. Request visibility and decision authorization check the stored owner and approver. [API rules](../procureflow/webapi.py) · [Signed token tests](../tests/platform/test_webapi.py) |
| Tools | MCP performs scope checks for each read-only tool. Calls use bounded sizes, validated arguments, and sanitized errors. Retryable transport failures have a bounded retry budget. [MCP tools](../procureflow/mcp_tools) · [Transport tests](../tests/mcp_tools/test_transport.py) |
| Model and evidence | Pydantic bounds intake and plans. The graph invokes required supplier, budget, and policy checks and treats model output and retrieved quotes as untrusted. A missing or invalid required check blocks progress. SHACL validates the ontology when the knowledge service loads it. [Graph](../procureflow/agent/runner.py) · [Evidence tests](../tests/evidence) |
| Financial write | An independent assigned human must approve. The production-shaped storage service rechecks the balance in the same transaction that stores the order and debit. Rollback, replay, restart, and concurrent approval tests cover the boundary. [Storage](../procureflow/storage.py) · [Transaction tests](../tests/platform/test_postgres.py) |
| Observability | Optional hosted traces use allowlisted stage outcomes and keyed request references. Offline results are available as local JSON. [Telemetry](../procureflow/observability.py) · [Redaction tests](../tests/platform/test_observability.py) |

Keep `.env`, GGUF weights, OAuth tokens, and private trace correlation keys outside Git. Use unique synthetic passwords and separate test data volumes. The Compose stack binds its public ports to host loopback. Its development issuer and shared synthetic user password are designed for local demonstration.

## Troubleshooting

| Symptom | Diagnostic |
| --- | --- |
| API or MCP returns 401 | Check the access token lifetime and whether its issuer, audience, authorized client and signature match the endpoint. Obtain a fresh token through device sign-in. |
| Decision returns 403 | Check the signed user's role and approval scope, then query the request as its owner to confirm the assigned approver. |
| Request is blocked after evidence collection | Inspect the failure category and the required supplier, budget, or policy evidence. Check the MCP service health and the OAuth client scopes. |
| Intake needs clarification | Supply the missing facts, including an explicit currency amount, quantity, and whether a price is per item or total. |
| Approval request survived restart | Look up the same request ID after services recover. Its stored assignee can resume it. Reusing an ID with changed input returns a conflict. |
| Model output is unreliable | Inspect labeled extraction and tool-planning results for that model. Compare the same held-out cases and keep the application approval gate in place. |
