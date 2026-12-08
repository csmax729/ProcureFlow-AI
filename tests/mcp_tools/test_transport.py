import asyncio
import json
import unittest
from dataclasses import dataclass

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from procureflow.agent import AgentRunner
from procureflow.mcp_tools import TOOL_SCOPES, MCPCallError, MCPClient, build_mcp
from procureflow.workflow import ProcureFlow

ENDPOINT = "https://procureflow.test/mcp"
ISSUER = "https://identity.test/realms/procureflow"


@dataclass(frozen=True)
class Principal:
    subject: str
    client_id: str
    scopes: frozenset[str]


class StubVerifier:
    async def verify(self, token: str) -> Principal:
        if token == "service-token":
            return Principal(
                "service", "procureflow-agent", frozenset(TOOL_SCOPES.values())
            )
        if token == "supplier-token":
            return Principal(
                "service", "procureflow-agent", frozenset({"supplier:read"})
            )
        if token == "wrong-client":
            return Principal("other", "another-client", frozenset(TOOL_SCOPES.values()))
        raise RuntimeError("untrusted bearer token")


class PolicyFixture:
    def search(self, query: str, top_k: int = 5) -> list[dict]:
        if query == "upstream failure":
            raise RuntimeError("upstream internal detail")
        if query == "no match":
            return []
        return [
            {
                "citation_id": "POLICY-001",
                "quote": f"Policy match for {query}.",
                "score": 1.0,
            }
        ][:top_k]


class OntologyFixture:
    def evidence(self, department: str) -> list[dict]:
        return [
            {
                "citation_id": "KG-001",
                "quote": f"Approver evidence for {department}.",
                "kind": "RDF",
            }
        ]


class ControlledModel:
    async def extract(self, message):
        return {
            "department": "engineering",
            "supplier": "dell",
            "item": "laptops",
            "quantity": 20,
            "unit_price_inr": 75_000,
        }

    async def plan(self, purchase):
        return {"checks": ["ontology_check"]}

    async def explain(self, record, evidence):
        return {"references": []}


class CountingTransport(httpx.AsyncBaseTransport):
    def __init__(
        self,
        delegate: httpx.AsyncBaseTransport,
        *,
        fail_count: int = 0,
        failure_status: int | None = None,
        slow: bool = False,
    ):
        self.delegate = delegate
        self.fail_count = fail_count
        self.failure_status = failure_status
        self.slow = slow
        self.initializations = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if (
            request.method == "POST"
            and json.loads(request.content).get("method") == "initialize"
        ):
            self.initializations += 1
            if self.slow:
                await asyncio.sleep(10)
            if self.initializations <= self.fail_count:
                if self.failure_status is not None:
                    return httpx.Response(self.failure_status, request=request)
                raise httpx.ConnectError("internal transport detail", request=request)
        return await self.delegate.handle_async_request(request)


class MCPTransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.workflow = ProcureFlow()
        server = build_mcp(
            self.workflow,
            StubVerifier(),
            issuer=ISSUER,
            resource_url=ENDPOINT,
            policy_retriever=PolicyFixture(),
            knowledge_graph=OntologyFixture(),
        )
        self.app = server.streamable_http_app()
        self.transport = httpx.ASGITransport(app=self.app)
        ready = asyncio.Event()
        self.shutdown = asyncio.Event()

        async def lifespan() -> None:
            # The SDK's AnyIO task group must enter and exit within the same task.
            async with self.app.router.lifespan_context(self.app):
                ready.set()
                await self.shutdown.wait()

        self.server_task = asyncio.create_task(lifespan())
        self.addAsyncCleanup(self.stop_server)
        await asyncio.wait_for(ready.wait(), timeout=2)

    async def stop_server(self) -> None:
        self.shutdown.set()
        await self.server_task

    def client(self, token: str = "service-token", **options) -> MCPClient:
        async def credentials() -> str:
            return token

        transport = options.pop("transport", self.transport)
        return MCPClient(ENDPOINT, credentials, transport=transport, **options)

    async def test_tools_use_sdk_structured_outputs_and_keep_orders_read_only(self):
        self.workflow.submit(
            {
                "request_id": "pending",
                "requester": "employee-demo",
                "department": "engineering",
                "supplier": "dell",
                "item": "laptops",
                "quantity": 1,
                "unit_price_inr": 75_000,
            }
        )
        client = self.client()
        supplier = await client.call("supplier_lookup", {"supplier": "dell"})
        self.assertTrue(supplier["approved"])
        budget = await client.call("budget_lookup", {"department": "engineering"})
        self.assertEqual(budget["available_budget_inr"], 2_000_000)
        policy = await client.call("policy_search", {"query": "supplier eligibility"})
        self.assertEqual(
            policy["results"],
            [
                {
                    "citation_id": "POLICY-001",
                    "quote": "Policy match for supplier eligibility.",
                }
            ],
        )
        self.assertEqual(
            await client.call("policy_search", {"query": "no match"}), {"results": []}
        )
        relationships = await client.call(
            "ontology_check", {"department": "engineering"}
        )
        self.assertEqual(
            relationships["results"],
            [{"citation_id": "KG-001", "quote": "Approver evidence for engineering."}],
        )
        order = await client.call("order_status", {"request_id": "pending"})
        self.assertEqual(
            order,
            {"request_id": "pending", "order_id": None, "status": "pending_approval"},
        )
        self.assertIsNone(self.workflow.get("pending")["order_id"])

    async def test_sdk_exposes_only_read_only_tools_and_fixed_service_errors(self):
        headers = {"Authorization": "Bearer service-token"}
        async with (
            httpx.AsyncClient(headers=headers, transport=self.transport) as http,
            streamable_http_client(ENDPOINT, http_client=http) as (
                read,
                write,
                _session_id,
            ),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            listed = (await session.list_tools()).tools
            self.assertEqual({tool.name for tool in listed}, set(TOOL_SCOPES))
            self.assertTrue(all(tool.annotations.readOnlyHint for tool in listed))
            failed = await session.call_tool(
                "policy_search", {"query": "upstream failure"}
            )
            self.assertTrue(failed.isError)
            self.assertNotIn("upstream internal detail", failed.model_dump_json())
            self.assertIn("temporarily unavailable", failed.model_dump_json())

    async def test_scope_denial_and_wrong_client_do_not_trigger_transport_retries(self):
        scoped_transport = CountingTransport(self.transport)
        scoped = self.client("supplier-token", transport=scoped_transport)
        self.assertTrue(
            (await scoped.call("supplier_lookup", {"supplier": "dell"}))["approved"]
        )
        with self.assertRaises(MCPCallError) as denied:
            await scoped.call("budget_lookup", {"department": "engineering"})
        self.assertEqual(scoped_transport.initializations, 2)
        self.assertNotIn("supplier-token", str(denied.exception))

        denied_transport = CountingTransport(self.transport)
        wrong_client = self.client("wrong-client", transport=denied_transport)
        with self.assertRaises(MCPCallError):
            await wrong_client.call("supplier_lookup", {"supplier": "dell"})
        self.assertEqual(denied_transport.initializations, 1)

    async def test_oauth_resource_metadata_and_missing_token_challenge(self):
        async with httpx.AsyncClient(transport=self.transport) as http:
            metadata = await http.get(
                "https://procureflow.test/.well-known/oauth-protected-resource/mcp"
            )
            self.assertEqual(metadata.status_code, 200)
            self.assertEqual(metadata.json()["resource"], ENDPOINT)
            response = await http.post(ENDPOINT, json={})
            self.assertEqual(response.status_code, 401)
            self.assertIn("resource_metadata", response.headers["www-authenticate"])

    async def test_transport_failures_and_timeouts_have_bounded_retries(self):
        flaky = CountingTransport(self.transport, fail_count=1)
        result = await self.client(transport=flaky).call(
            "supplier_lookup", {"supplier": "dell"}
        )
        self.assertTrue(result["approved"])
        self.assertEqual(flaky.initializations, 2)

        slow = CountingTransport(self.transport, slow=True)
        with self.assertRaisesRegex(MCPCallError, "deadline"):
            await self.client(transport=slow, timeout_seconds=0.1).call(
                "supplier_lookup", {"supplier": "dell"}
            )
        self.assertEqual(slow.initializations, 2)

    async def test_retries_temporary_server_overload_and_stops_after_exhaustion(self):
        overloaded = CountingTransport(self.transport, fail_count=1, failure_status=503)
        result = await self.client(transport=overloaded).call("supplier_lookup", {"supplier": "dell"})
        self.assertTrue(result["approved"])
        self.assertEqual(overloaded.initializations, 2)

        unavailable = CountingTransport(self.transport, fail_count=3, failure_status=503)
        with self.assertRaisesRegex(MCPCallError, "deadline"):
            await self.client(transport=unavailable).call("supplier_lookup", {"supplier": "dell"})
        self.assertEqual(unavailable.initializations, 2)

    async def test_unknown_tool_stops_before_credentials_or_transport(self):
        credential_calls = []

        async def credentials() -> str:
            credential_calls.append(1)
            return "service-token"

        client = MCPClient(ENDPOINT, credentials, transport=self.transport)
        with self.assertRaisesRegex(MCPCallError, "allowlist"):
            await client.call("create_purchase_order", {"request_id": "pending"})
        self.assertEqual(credential_calls, [])

    async def test_agent_collects_mcp_evidence_and_blocks_when_required_scope_is_absent(
        self,
    ):
        message = "Purchase 20 laptops from Dell for engineering at INR 75,000 each."
        runner = AgentRunner(ControlledModel(), self.workflow, tools=self.client())
        pending = await runner.begin("via-mcp", "employee-demo", message)
        self.assertEqual(pending["status"], "pending_approval")
        self.assertEqual(pending["request"]["approver"], "finance-director")
        self.assertIsNone(pending["request"]["order_id"])
        self.assertIn("KG-001", {item["citation_id"] for item in pending["evidence"]})

        restricted = AgentRunner(
            ControlledModel(), self.workflow, tools=self.client("supplier-token")
        )
        blocked = await restricted.begin("denied-mcp", "employee-demo", message)
        self.assertEqual(blocked["status"], "blocked")
        self.assertIn("budget lookup", blocked["reason"])
        self.assertEqual(
            [record["request_id"] for record in self.workflow.list_requests()],
            ["via-mcp"],
        )
