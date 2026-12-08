# ProcureFlow AI résumé bullets

- Built a Python and FastAPI procurement application with an eight-node LangGraph workflow, LangChain structured outputs, five scoped MCP tools, and PostgreSQL checkpointing for independent human approval.
- Built ChromaDB policy retrieval with Sentence Transformers, MiniLM, BGE-small, TF-IDF, and maximum marginal relevance. Benchmarked 32 configurations across 48 labeled queries and measured 97.62% Recall@5 for the strongest held-out MiniLM setting.
- Expanded golden evaluation from 26 to 68 synthetic scenarios and added Pytest and GitHub Actions regression gates. The scripted benchmark passed 68/68 cases and matched 330/330 labeled intake fields.
- Hardened OAuth 2.0, OIDC, JWT, and role-based access with Keycloak. Passed 22/22 platform integration checks and verified one INR 100,000 simulated debit across a Docker Compose restart and approval replay.
- Evaluated two Qwen2.5 models on the same 24 held-out cases using CPU llama.cpp and surfaced routing accuracy, citation quality, latency, and failure breakdowns in Streamlit.

## Evidence

- [Architecture and tool design](architecture.md)
- [CPU retrieval comparison](retrieval.md#measured-results)
- [Scripted benchmark](../reports/agent-v2-baseline.json) · [Regression replay](../reports/agent-v2-regression.json)
- [Platform integration](../reports/agent-integration.json) · [Authenticated Compose demonstration](../reports/authenticated-demo.json)
- [Live model comparison](../reports/agent-live-model-comparison.md) · [Dashboard capture](assets/retrieval-dashboard.jpg)
