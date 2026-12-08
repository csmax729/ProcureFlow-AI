# ProcureFlow AI

ProcureFlow AI is a synthetic procurement and compliance platform. An employee describes a purchase in natural language. A LangGraph workflow extracts the details, checks supplier and budget evidence through MCP, cites policy and ontology sources, and pauses for an assigned human approver. PostgreSQL records the decision, budget change, and simulated order.

A request for 20 Dell laptops at ₹75,000 per laptop routes to the finance director. An eligible purchase creates an order after approval. A rejection ends the workflow and records the reason.

## Quick start

Use Python 3.11 or 3.12 and `uv` for the full platform. These commands run without a model service or database.

```powershell
git clone --branch codex/agentic-platform https://github.com/csmax729/ProcureFlow-AI.git
Set-Location ProcureFlow-AI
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

The reproducible smoke script uses `employee-demo` and `engineering-manager`. It verifies a rejected request, tool and policy evidence, restart, approval replay, and one ₹1,00,000 debit. [Demonstration command](docs/playbook.md#exercise-the-authenticated-workflow) · [Measured demonstration](reports/authenticated-demo.json)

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
uv run --locked python -m procureflow.benchmarks --dataset data/golden/procurement-v2 --split all --provider scripted --baseline reports/agent-v2-baseline.json --fail-on-regression --min-workflow-pass-rate 1
uv run --locked python -m procureflow.evidence compare --split dev --baseline reports/retrieval-neural-dev.json --fail-on-regression
```

Streamlit presents scripted, live, retrieval, and integration results from the run reports. The scripted run passed 68 cases across equally sized development and held-out splits. It matched all 330 labeled extraction fields and recorded zero orders across six unauthorized attempts. [Scripted workflow report](reports/agent-v2-baseline.json) · [Regression replay](reports/agent-v2-regression.json)

On the same 24 held-out live cases, Qwen2.5 1.5B passed 13 and matched 107 of 120 extraction fields. Qwen2.5 0.5B passed 3 and matched 85 of 120. The comparison captures field errors, missing evidence, stage coverage, and latency. [Measured model comparison](reports/agent-live-model-comparison.md) · [Live reproduction](docs/evaluation.md#run-the-live-model-comparison)

The CPU retrieval study measured 32 configurations on each 24-query split, using both lexical baselines and the pinned MiniLM and BGE-small models. The development-selected configuration achieved 0.8095 Recall@5 and 0.8203 nDCG@5 on held-out queries. Every tested configuration returned passages for all three irrelevant held-out queries. [Neural setup and methodology](docs/retrieval.md) · [Held-out measurements](reports/retrieval-neural-held-out.md)

![Streamlit dashboard displaying the measured held-out retrieval results](docs/assets/retrieval-dashboard.jpg)

## Explore the implementation

- Follow the state transitions, storage boundaries, and approval decision. [Architecture](docs/architecture.md)
- Walk through the demo and use the task map to study the code. [Playbook](docs/playbook.md)
- Review design trade-offs for authorization, knowledge, and model reproducibility. [Architecture decisions](docs/adr)
- Inspect the evidence, limitations, and release status. [Implementation audit](docs/implementation-audit.md) · [Security design](docs/security.md) · [Release notes](docs/release-notes.md)
- Prepare to explain each design decision and measured takeaway. [Interview guide](docs/interview.md) · [Verified résumé bullets](docs/resume.md)
