"""OAuth-protected read-only procurement tools served by the MCP Python SDK."""

import asyncio
from typing import Annotated, Protocol, TypeVar
from urllib.parse import urlsplit

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, StringConstraints

from ..agent.models import Slug, StructuredOutput
from ..agent.tools import (
    BudgetEvidence,
    LocalEvidence,
    OntologyEvidence,
    PolicyEvidence,
    SupplierEvidence,
    Workflow,
)
from ..workflow import RequestNotFound

TOOL_SCOPES = {
    "supplier_lookup": "supplier:read",
    "budget_lookup": "finance:read",
    "policy_search": "policy:read",
    "order_status": "procurement:read",
    "ontology_check": "ontology:read",
}

READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
Query = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)
]
ToolOutput = TypeVar("ToolOutput", bound=StructuredOutput)


class Principal(Protocol):
    @property
    def subject(self) -> str: ...

    @property
    def client_id(self) -> str | None: ...

    @property
    def scopes(self) -> frozenset[str]: ...


class Verifier(Protocol):
    async def verify(self, token: str) -> Principal: ...


class PolicyRetriever(Protocol):
    def search(self, query: str, top_k: int = 5) -> list[dict]: ...


class KnowledgeGraph(Protocol):
    def evidence(self, department: str) -> list[dict]: ...


class OrderStatus(StructuredOutput):
    request_id: Slug
    order_id: str | None
    status: str


class OIDCTokenVerifier(TokenVerifier):
    def __init__(self, verifier: Verifier, client_id: str) -> None:
        self._verifier = verifier
        self._client_id = client_id

    async def verify_token(self, token: str) -> AccessToken | None:
        # The shared verifier checks issuer, signature, expiry and the MCP audience.
        try:
            principal = await self._verifier.verify(token)
        except RuntimeError:
            return None
        if principal.client_id != self._client_id:
            return None
        return AccessToken(
            token=token,
            client_id=self._client_id,
            subject=principal.subject,
            scopes=sorted(principal.scopes),
        )


class ProcurementReads:
    def __init__(
        self,
        workflow: Workflow,
        policy_retriever: PolicyRetriever | None,
        knowledge_graph: KnowledgeGraph | None,
    ) -> None:
        self._workflow = workflow
        self._local = LocalEvidence(workflow)
        self._policy_retriever = policy_retriever
        self._knowledge_graph = knowledge_graph

    async def execute(
        self, name: str, arguments: dict, output: type[ToolOutput]
    ) -> ToolOutput:
        token = get_access_token()
        if token is None or TOOL_SCOPES[name] not in token.scopes:
            raise ToolError(f"Required scope: {TOOL_SCOPES[name]}.")

        try:
            async with asyncio.timeout(4):
                return output.model_validate(await self._read(name, arguments))
        except RequestNotFound:
            raise ToolError("Purchase request was not found.") from None
        except Exception:  # noqa: BLE001
            # Preserve a fixed error response even if an upstream service exposes private details.
            raise ToolError(
                "The procurement evidence tool is temporarily unavailable."
            ) from None

    async def _read(self, name: str, arguments: dict) -> dict:
        if name == "policy_search" and self._policy_retriever is not None:
            results = await asyncio.to_thread(
                self._policy_retriever.search, arguments["query"], top_k=5
            )
            return {"results": self._references(results)}

        if name == "ontology_check" and self._knowledge_graph is not None:
            department = arguments["department"]
            results = await asyncio.to_thread(
                self._knowledge_graph.evidence, department
            )
            return {"department": department, "results": self._references(results)}

        if name == "order_status":
            record = await asyncio.to_thread(
                self._workflow.get, arguments["request_id"]
            )
            return {key: record[key] for key in ("request_id", "order_id", "status")}

        return await self._local.call(name, arguments)

    @staticmethod
    def _references(results: list[dict]) -> list[dict]:
        return [
            {key: item[key] for key in ("citation_id", "quote")} for item in results[:5]
        ]


def build_mcp(
    workflow: Workflow,
    verifier: Verifier,
    *,
    issuer: str,
    resource_url: str,
    policy_retriever: PolicyRetriever | None = None,
    knowledge_graph: KnowledgeGraph | None = None,
    allowed_client_id: str = "procureflow-agent",
    allowed_hosts: tuple[str, ...] = (),
) -> FastMCP:
    """Create the scoped MCP server. The resource URL names its HTTP tool endpoint."""
    resource = urlsplit(str(AnyHttpUrl(resource_url)))
    if (
        resource.username is not None
        or resource.password is not None
        or resource.query
        or resource.fragment
    ):
        raise ValueError("The MCP resource URL must contain only its origin and path.")
    reads = ProcurementReads(workflow, policy_retriever, knowledge_graph)
    server = FastMCP(
        "ProcureFlow evidence",
        instructions="Read synthetic procurement evidence and simulated order status.",
        streamable_http_path=resource.path or "/",
        stateless_http=True,
        json_response=True,
        max_request_body_size=8_192,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(issuer),
            resource_server_url=AnyHttpUrl(resource_url),
            validate_token_resource=False,
        ),
        token_verifier=OIDCTokenVerifier(verifier, allowed_client_id),
        transport_security=TransportSecuritySettings(
            allowed_hosts=[
                resource.netloc,
                "127.0.0.1:*",
                "localhost:*",
                "[::1]:*",
                *allowed_hosts,
            ],
            allowed_origins=[f"{resource.scheme}://{resource.netloc}"],
        ),
    )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    async def supplier_lookup(supplier: Slug) -> SupplierEvidence:
        """Read a supplier's approved status from the synthetic register."""
        return await reads.execute(
            "supplier_lookup", {"supplier": supplier}, SupplierEvidence
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    async def budget_lookup(department: Slug) -> BudgetEvidence:
        """Read the currently available budget for a synthetic department."""
        return await reads.execute(
            "budget_lookup", {"department": department}, BudgetEvidence
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    async def policy_search(query: Query) -> PolicyEvidence:
        """Find cited excerpts from synthetic procurement policies."""
        return await reads.execute("policy_search", {"query": query}, PolicyEvidence)

    @server.tool(annotations=READ_ONLY, structured_output=True)
    async def ontology_check(department: Slug) -> OntologyEvidence:
        """Read modeled procurement relationships for a synthetic department."""
        return await reads.execute(
            "ontology_check", {"department": department}, OntologyEvidence
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    async def order_status(request_id: Slug) -> OrderStatus:
        """Read the status and simulated order ID for one purchase request."""
        return await reads.execute(
            "order_status", {"request_id": request_id}, OrderStatus
        )

    return server
