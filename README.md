# ProcureFlow AI

ProcureFlow AI is a synthetic procurement and compliance platform. An employee describes a purchase in natural language. A LangGraph workflow extracts the details, checks supplier and budget evidence through MCP, cites policy and ontology sources, and pauses for an assigned human approver. PostgreSQL records the decision, budget change, and simulated order.

A request for 20 Dell laptops at ₹75,000 per laptop routes to the finance director. An eligible purchase creates an order after approval. A rejection ends the workflow and records the reason.

## Quick start

Use Python 3.11 or 3.12 and `uv` for the full platform. These commands run without a model service or database.

```powershell
uv sync --locked
uv run --locked python -m procureflow demo
uv run --locked python -m procureflow evaluate
uv run --locked python -m pytest -q
```

The legacy demo and evaluation also run directly with Python 3.11–3.14 and the standard library. The full suite uses `PROCUREFLOW_TEST_DATABASE_URL` for PostgreSQL integration tests. Supply a separate test database to exercise those tests locally.

## Run the authenticated demo

1. Copy `.env.example` to `.env` and fill the four password and client-secret values with separately generated URL-safe strings. The Keycloak test users share the password in `PROCUREFLOW_DEMO_USER_PASSWORD`.
2. Start a model provider on the Docker host. The playbook includes the Ollama download, the tested Qwen2.5 1.5B llama.cpp route, and the matching `.env` values. To use OpenAI, set `PROCUREFLOW_MODEL_PROVIDER=openai`, `PROCUREFLOW_MODEL_NAME`, and `OPENAI_API_KEY` in `.env`. [Local model setup](docs/playbook.md#configure-a-model-for-compose)
3. Start Streamlit, FastAPI, MCP, PostgreSQL, and Keycloak. Open Streamlit at `http://127.0.0.1:8501`. The API and issuer are available on `127.0.0.1:8000` and `localhost:8080`.

```powershell
docker compose up --build -d
docker compose ps
```

4. In a separate terminal, capture a short-lived access token. Open the verification address printed to the terminal, sign in as `employee-demo`, enter the device code, and approve the requested access. Paste the token into the **OAuth access token** field in Streamlit.

```powershell
$token = uv run --locked python -m procureflow.device
Set-Clipboard -Value $token
```

5. Submit a natural-language request and copy its displayed request ID. Repeat device sign-in as `finance-director` for the ₹15,00,000 example, or `engineering-manager` for a smaller Engineering request. Use a private browser window for the second sign-in so you can select the approver account. Load the pending request as that user and record a decision. Inspect its outcome, citations, and audit events. [Walkthrough and examples](docs/playbook.md)

Run `docker compose down` to stop the services. PostgreSQL and Keycloak data persist in their named volumes.

| API route | Purpose |
| --- | --- |
| `GET /healthz` | Check service readiness |
| `GET /v1/identity` | Read the signed-in user's roles and scopes |
| `POST /v1/requests` | Submit `{request_id, message}` |
| `GET /v1/requests/{id}` | Read a request and its workflow state |
| `POST /v1/requests/{id}/decision` | Record `{approved}` as the authenticated assignee |

## Run an evaluation

```powershell
uv run --locked python -m procureflow.benchmarks --split all --provider scripted --output reports/agent-offline.json
uv run --locked python -m procureflow.evidence compare --split dev --output reports/retrieval-dev.json
uv run --locked python -m procureflow.evidence compare --split held-out --output reports/retrieval-held-out.json
```

Streamlit reads the generated reports in its evaluation view. The scripted offline benchmark passed 26 of 26 cases and recovered all 30 labeled extraction fields, with zero orders from three unauthorized approval attempts. Those results measure workflow behavior with a simulated model. [Offline workflow report](reports/agent-offline.json)

A separate local llama.cpp benchmark with Qwen2.5 1.5B Instruct Q4_K_M passed two held-out purchase cases, extracted all 10 labeled fields, and recorded model-generated explanations with valid citations in both. The sample covers one standard purchase and one high-value purchase. [Live model sample](reports/agent-live-sample.json)

The included retrieval reports cover eight development queries, eight held-out queries, and sixteen configurations. Held-out Recall@5 ranged from 81.25% to 100% and MRR@5 from 0.8125 to 0.9375. The comparison uses word and character-trigram TF-IDF embeddings, exact cosine scoring, and optional MMR. [Development retrieval report](reports/retrieval-dev.json) · [Held-out retrieval report](reports/retrieval-held-out.json) · [Implementation audit](docs/implementation-audit.md)

## Explore the implementation

- Follow the state transitions, storage boundaries, and approval decision. [Architecture](docs/architecture.md)
- Walk through the demo and use the task map to study the code. [Playbook](docs/playbook.md)
- Review design trade-offs for authorization, knowledge, and model reproducibility. [Architecture decisions](docs/adr)
