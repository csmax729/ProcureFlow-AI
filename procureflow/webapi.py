"""FastAPI endpoints for authenticated procurement and human decisions."""

from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2AuthorizationCodeBearer
from psycopg import Error as PostgresError
from pydantic import BaseModel, Field, StringConstraints

from .agent import AgentRunner, AgentUnavailable
from .agent.models import Slug, StructuredOutput
from .security import API_SCOPES, AuthError, OIDCVerifier, Principal
from .workflow import InvalidRequest, RequestConflict, RequestNotFound, UnauthorizedDecision


class IntakeRequest(StructuredOutput):
    request_id: Slug
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ApprovalRequest(StructuredOutput):
    approved: bool


class Evidence(BaseModel):
    source: str
    citation_id: str
    quote: str


class AuditEvent(BaseModel):
    event: str
    actor: str
    detail: str
    timestamp: str


class PurchaseRecord(BaseModel):
    request_id: str
    requester: str
    department: str
    supplier: str
    item: str
    quantity: int
    unit_price_inr: int
    total_inr: int
    status: Literal["pending_approval", "rejected", "escalated", "ordered"]
    reason: str
    approver: str | None
    order_id: str | None
    policy_ids: list[str]
    audit_events: list[AuditEvent]


class RequestView(BaseModel):
    request_id: str
    requester: str
    status: Literal["pending_approval", "rejected", "escalated", "ordered", "needs_clarification", "blocked", "processing"]
    reason: str
    missing_fields: list[str]
    request: PurchaseRecord | None
    planned_checks: list[str]
    checks: list[str]
    evidence: list[Evidence]
    explanation: str
    failure_category: str | None = None
    explanation_source: str | None = None


class IdentityView(BaseModel):
    username: str
    roles: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=list)


def _require(principal: Principal, scope: str, *roles: str) -> None:
    if scope not in principal.scopes or principal.roles.isdisjoint(roles):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This action requires a matching role and scope.")


def _visible(principal: Principal, view: dict) -> None:
    record = view["request"]
    is_own = principal.username == view["requester"]
    is_assigned = (
        "procurement-approver" in principal.roles
        and record is not None
        and principal.username == record["approver"]
    )
    if not (is_own or is_assigned or "procurement-auditor" in principal.roles):
        raise RequestNotFound("No agent submission exists for that ID.")


def build_api(
    authorization_url: str, token_url: str, *, lifespan=None,
    runner: AgentRunner | None = None, verifier: OIDCVerifier | None = None,
) -> FastAPI:
    app = FastAPI(title="ProcureFlow AI", version="0.2.0", lifespan=lifespan)
    if runner is not None and verifier is not None:
        app.state.runner = runner
        app.state.verifier = verifier
    oauth = OAuth2AuthorizationCodeBearer(
        authorizationUrl=authorization_url, tokenUrl=token_url, scopes=API_SCOPES,
    )

    async def identity(request: Request, token: Annotated[str, Depends(oauth)]) -> Principal:
        try:
            return await request.app.state.verifier.verify(token)
        except AuthError:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Invalid OAuth access token.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from None

    error_codes = {
        InvalidRequest: 400,
        RequestNotFound: 404,
        UnauthorizedDecision: 403,
        RequestConflict: 409,
        AgentUnavailable: 503,
        PostgresError: 503,
    }

    async def workflow_error(_: Request, error: Exception) -> JSONResponse:
        code = next(code for kind, code in error_codes.items() if isinstance(error, kind))
        detail = "The procurement workflow is temporarily unavailable." if code == 503 else str(error)
        return JSONResponse({"detail": detail}, status_code=code)

    for kind in error_codes:
        app.add_exception_handler(kind, workflow_error)

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/identity", response_model=IdentityView)
    async def whoami(principal: Annotated[Principal, Depends(identity)]) -> IdentityView:
        return IdentityView(username=principal.username, roles=sorted(principal.roles), scopes=sorted(principal.scopes))

    @app.post("/v1/requests", response_model=RequestView)
    async def submit(
        body: IntakeRequest, request: Request, principal: Annotated[Principal, Depends(identity)],
    ) -> dict:
        _require(principal, "requests:submit", "procurement-requester")
        return await request.app.state.runner.begin(body.request_id, principal.username, body.message)

    @app.get("/v1/requests/{request_id}", response_model=RequestView)
    async def get(
        request_id: Slug, request: Request, principal: Annotated[Principal, Depends(identity)],
    ) -> dict:
        _require(principal, "requests:read", "procurement-requester", "procurement-approver", "procurement-auditor")
        view = await request.app.state.runner.status(request_id)
        _visible(principal, view)
        return view

    @app.post("/v1/requests/{request_id}/decision", response_model=RequestView)
    async def decide(
        request_id: Slug, body: ApprovalRequest, request: Request,
        principal: Annotated[Principal, Depends(identity)],
    ) -> dict:
        _require(principal, "requests:approve", "procurement-approver")
        return await request.app.state.runner.decide(request_id, principal.username, body.approved)

    return app
