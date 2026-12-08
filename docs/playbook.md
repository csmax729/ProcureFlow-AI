# ProcureFlow AI playbook

## Establish the baseline

Use the repository root and follow the Python setup in the README. The baseline demo and evaluation work offline with synthetic records.

```powershell
python -m procureflow demo
python -m procureflow evaluate
python -m unittest -v tests/test_api.py tests/test_workflow.py
```

The first command prints both snapshots of a ₹15,00,000 laptop request. The submitted snapshot has `pending_approval` and `order_id` set to `null`. The recorded approval produces `ordered` and adds a `purchase_order_created` audit event. The second command compares actual and expected states across the baseline scenarios. The tests include a loopback server, which requires local TCP access.

### Trace a request and explain the decision

1. Inspect the `submitted` response from the laptop demo. Read `status`, `approver`, and `policy_ids`. Find the reason for the policy threshold in the [architecture notes](architecture.md#legacy-local-demo).
2. For a second test request, send a decision with an actor label other than the assigned approver. The baseline returns HTTP 403 and records `decision_denied`. Read the request again and check that `order_id` is still `null`.
3. On that request, record `approved = $false` with the assigned actor. Check that `status` is `rejected` and that a subsequent approval conflicts. Use a fresh request ID to exercise a successful path.
4. On the successful path, replay the same approval and compare the order ID and audit events. Read the [budget and replay tests](../tests/test_workflow.py) and trace where the approval checks current funds before creating the order.

### Representative requests

| Scenario | Input or action | Expected evidence |
| --- | --- | --- |
| Routine purchase | One ₹75,000 laptop from an eligible supplier for Engineering | `engineering-manager` assigned, with no order until approval |
| High-value purchase | Twenty ₹75,000 laptops for Engineering | `finance-director` assigned, with one order after acceptance |
| Supplier exception | Replace the supplier with `unknown-supplier` | `escalated` with supplier eligibility as the reason |
| Budget exception | Request forty ₹75,000 laptops for Engineering | `rejected` with insufficient funds as the reason |
| Human rejection | Decline a compliant request as the assigned approver | `rejected`, a human decision audit event, and no order |
| Competing approvals | Approve two ₹15,00,000 requests against the ₹20,00,000 starting budget | One order and one rejection after the funds recheck |

### Baseline skill and task map

| Skill | Task | Inspect |
| --- | --- | --- |
| Typed Python domain rules | Follow field validation and explain the distinction between a request payload and its lifecycle record | [Workflow implementation](../procureflow/workflow.py) |
| API contracts | Trace one `POST` request from JSON parsing to a status code and returned record | [API implementation](../procureflow/api.py) and [API tests](../tests/test_api.py) |
| Workflow correctness | Explain how independent human approval and idempotent execution affect budget safety | [Workflow tests](../tests/test_workflow.py) and [authorization ADR](adr/0001-deterministic-authorization.md) |
| Evaluation | Identify which outcomes the deterministic runner compares and limitations of their sample size | [Baseline evaluator](../procureflow/evaluation.py) |

The [implementation audit](implementation-audit.md) maps the remaining learning areas to the evidence expected from each phase.

## Configure a model for Compose

Run the model service on the Docker host. The API container uses `host.docker.internal` to reach it. Set the model service to listen on a host interface reachable from Docker. [Docker Desktop networking](https://docs.docker.com/desktop/features/networking/)

### Ollama

Start Ollama on the host. If you run it from PowerShell, stop any existing Ollama instance before starting a replacement listener. [Ollama host settings](https://docs.ollama.com/faq#how-can-i-expose-ollama-on-my-network)

```powershell
$env:OLLAMA_HOST = '0.0.0.0:11434'
ollama serve
```

In a second terminal, download the default chat model. [Qwen2.5 in the Ollama registry](https://ollama.com/library/qwen2.5) · [Ollama CLI](https://docs.ollama.com/cli)

```powershell
ollama pull qwen2.5:7b
```

Set the provider and its endpoint in `.env`.

```dotenv
PROCUREFLOW_MODEL_PROVIDER=ollama
PROCUREFLOW_MODEL_NAME=qwen2.5:7b
PROCUREFLOW_OLLAMA_BASE_URL=http://host.docker.internal:11434
```

### llama.cpp

Run llama.cpp with Qwen2.5 1.5B Instruct Q4_K_M, the model used in the checked-in live sample. Download the GGUF from Qwen, then point `-m` to its local path. Keep the server running while using the Compose platform. [Qwen GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/main/qwen2.5-1.5b-instruct-q4_k_m.gguf) · [llama.cpp server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) · [Live model sample](../reports/agent-live-sample.json)

```powershell
llama-server -m 'C:\models\qwen2.5-1.5b-instruct-q4_k_m.gguf' --alias procureflow-local --host 0.0.0.0 --port 8012 --ctx-size 4096
```

Use the server's alias as the model name and its OpenAI-compatible `/v1` endpoint in `.env`.

```dotenv
PROCUREFLOW_MODEL_PROVIDER=llamacpp
PROCUREFLOW_MODEL_NAME=procureflow-local
PROCUREFLOW_LLAMACPP_BASE_URL=http://host.docker.internal:8012/v1
```

To repeat the two-case standalone benchmark from the host, point the CLI to its local endpoint.

```powershell
uv run --locked python -m procureflow.benchmarks --split heldout --provider llamacpp --model procureflow-local --llamacpp-base-url http://127.0.0.1:8012/v1 --limit 2 --output reports/agent-live-local.json
```

## Exercise the authenticated workflow

Use the scripted smoke test with a live CPU model and a disposable local Compose application. Reserve at least ₹1,00,000 in the synthetic Engineering budget. Sign in as `employee-demo` and then `engineering-manager` when prompted. The script exercises policy and ontology evidence, denies requester approval, rejects a ₹40,000 purchase, restarts API and MCP, and verifies replay and one ₹1,00,000 debit for the approved purchase.

```powershell
docker compose up --build --detach --wait
uv run --locked python -m infra.demo --env-file .env --output reports/authenticated-demo.json
```

Include `--project <compose-project>` if you started the stack with a project name. Browse to `http://127.0.0.1:8501` and open **Evaluation** to inspect measured files. [Demonstration script](../infra/demo.py) · [API setup](../README.md#run-the-authenticated-demo)

Start the platform and Streamlit, and complete device sign-in as `employee-demo`. Open a private browser session when switching users if the identity provider reuses the current user. [Setup and sign-in](../README.md#run-the-authenticated-demo)

1. Submit `Purchase 20 laptops from Dell for Engineering at INR 75000 each.` In **Cited evidence**, identify which passages support the supplier, budget, and relationship checks. Copy the request ID and confirm the assigned reviewer is `finance-director`.
2. Sign in as `finance-director` and look up the request by ID. Choose **Approve** and record the decision. In **Audit trail**, identify the approving actor and order creation event.
3. Create a second request and reject it as the assigned approver. Compare its audit trail to the first. Test clarification with a request missing the supplier and quantity. Use a fresh ID for a changed request payload when testing through the API.
4. Replay a recorded approval using the same authenticated actor and request ID. The stored order reference and budget debit stay tied to the original transaction. Read the [PostgreSQL integration tests](../tests/platform/test_postgres.py) for the concurrent approval and restart cases.

### Try a standalone model intake

With an Ollama model loaded, use its served model name in the `--model` argument. The intake run shows extraction, evidence checks, and the approval status in a local in-memory workflow.

```powershell
uv run --locked python -m procureflow agent-intake 'Purchase 20 laptops from Dell for Engineering at INR 75000 each.' --provider ollama --model qwen2.5:7b
```

For a llama.cpp server, select `--provider llamacpp`, pass its served model name, and set `--llamacpp-url` to the compatible `/v1` endpoint. Check the case for fields the model requested clarification on and evidence IDs used in the explanation. [Provider implementation](../procureflow/agent/models.py)

## Inspect evidence and evaluation

```powershell
uv run --locked python -m procureflow.evidence search 'unapproved supplier directory onboarding' --top-k 3
uv run --locked python -m procureflow.evidence validate-graph --department engineering
uv run --locked python -m procureflow.evidence compare --split held-out --output reports/retrieval-held-out.json
```

Compare the first retrieved `quote` with the source Markdown. Note how `citation_id`, `source_revision`, and the generated index fingerprint record what a reviewer can reproduce. Open the held-out report in Streamlit's **Evaluation** tab. Compare fixed and recursive chunking under the same vector model and retrieval mode. Then compare the model or retrieval mode while holding the rest of the setup fixed.

Each report measures source-level macro Recall@K and MRR over chunk-ranked results from eight questions in its split. Median lookup latency includes reading vector records from Chroma and scoring them. The experiment uses a small policy collection and lexical embeddings. Discuss these conditions when interpreting the scores. [Retrieval dataset](../data/policies/retrieval-cases.json) · [Experiment implementation](../procureflow/evidence/retrieval_eval.py)

Run the scripted benchmark with its reference report to reproduce the CI regression check.

```powershell
uv run --locked python -m procureflow.benchmarks --split all --provider scripted --baseline reports/agent-offline.json --fail-on-regression
```

Use the benchmark's model, prompt version, and dataset fingerprint to identify comparable runs. Read a passed injected-failure case and determine whether the workflow correctly blocked, escalated, or recovered. The live sample covers two held-out approval cases. The scripted suite also covers the decision boundaries, timeout paths, and malformed evidence. [Scripted evaluation](../reports/agent-offline.json) · [Live model sample](../reports/agent-live-sample.json)

For an opted-in LangSmith run, set `LANGSMITH_API_KEY` in the benchmark process environment and add `--publish-langsmith`. For model traces from the Compose API, set the key in the local `.env` and enable `PROCUREFLOW_TRACE_MODEL=true`. [Benchmark publishing code](../procureflow/benchmarks/__main__.py) · [Compose configuration](../compose.yaml)

## Platform skill and task map

| Skill | Task | Inspect |
| --- | --- | --- |
| Typed Python and workflow orchestration | Follow an eligible request through extraction, evidence, compliance, checkpoint, and resume. Explain what changes when a dependency fails | [Agent runner](../procureflow/agent/runner.py) · [Graph tests](../tests/agent/test_runner.py) |
| Model-assisted tool use | Trace how the selected provider proposes checks and how the application validates an explanation's citations | [Agent models](../procureflow/agent/models.py) · [Reproducibility ADR](adr/0003-model-reproducibility.md) |
| MCP and reliability | Identify the service credential and scope required for a supplier or budget lookup. Follow timeout, retry, and execution-denial tests | [MCP integration tests](../tests/mcp_tools/test_transport.py) |
| Auth and persistence | Explain why an assigned-approver scope still requires an identity match and how a concurrent debit stays transactional | [API security tests](../tests/platform/test_webapi.py) · [PostgreSQL integration tests](../tests/platform/test_postgres.py) |
| Policy retrieval | Change one retrieval setting at a time and trace the improvement or regression from a labeled query to a quote | [Policy index](../procureflow/evidence/policies.py) · [Retrieval reports](../reports) |
| Knowledge graph | Follow the department approver relation through RDF, SPARQL, and SHACL. Explain the failure when the manager belongs to another department | [Ontology fixtures](../data/ontology) · [Ontology tests](../tests/evidence/test_knowledge.py) |
| Evaluation and deployment | Compare offline and configured provider runs and explain which regression checks run in CI | [Benchmark package](../procureflow/benchmarks) · [CI workflow](../.github/workflows/ci.yml) |
