"""Checkpointed LangGraph orchestration around the deterministic workflow."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from functools import wraps
from typing import Literal, TypedDict, TypeVar

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, StateSnapshot, interrupt
from langsmith import tracing_context
from pydantic import BaseModel, ValidationError

from ..observability import Telemetry
from ..workflow import (
    APPROVED_SUPPLIERS,
    InvalidRequest,
    RequestConflict,
    RequestNotFound,
    UnauthorizedDecision,
    validate_slug,
)
from .models import (
    REQUIRED_CHECKS,
    AgentModel,
    CheckPlan,
    GroundedExplanation,
    Intake,
    Slug,
    StructuredOutput,
    ToolName,
)
from .tools import (
    BudgetEvidence,
    LocalEvidence,
    OntologyEvidence,
    PolicyEvidence,
    ReadOnlyTools,
    SupplierEvidence,
    Workflow,
)

MODEL_TIMEOUT_SECONDS = 65
TOOL_TIMEOUT_SECONDS = 5
MAX_MESSAGE_LENGTH = 4_000
POLICY_QUERY = (
    "procurement supplier eligibility, available budget, and approval requirements"
)
Output = TypeVar("Output", bound=BaseModel)
FailureCategory = Literal["llm", "tool", "agent", "retrieval", "data"]
ExplanationSource = Literal["model", "fallback"]


class AgentUnavailable(RuntimeError):
    """The agent could not read or advance the saved workflow."""


class EvidenceMismatch(ValueError):
    """Evidence did not describe the intended check."""


class ApprovalDecision(StructuredOutput):
    actor: Slug
    approved: bool


class AgentState(TypedDict, total=False):
    request_id: str
    requester: str
    message: str
    status: str
    reason: str
    failure_category: FailureCategory
    missing_fields: list[str]
    purchase: dict
    planned_checks: list[ToolName]
    checks: list[ToolName]
    evidence: list[dict]
    references: list[dict]
    explanation_source: ExplanationSource
    request: dict
    decision: dict


class AgentRunner:
    """Run and resume procurement threads without giving the model write tools."""

    def __init__(
        self,
        model: AgentModel,
        workflow: Workflow,
        *,
        tools: ReadOnlyTools | None = None,
        checkpointer: BaseCheckpointSaver | None = None,
        thread_lock: Callable[[str], AbstractAsyncContextManager[None]] | None = None,
        telemetry: Telemetry | None = None,
    ) -> None:
        self._model = model
        self._workflow = workflow
        self._tools = tools if tools is not None else LocalEvidence(workflow)
        self._telemetry = telemetry if telemetry is not None else Telemetry()
        self._locks = tuple(asyncio.Lock() for _ in range(64))
        self._thread_lock = thread_lock if thread_lock is not None else self._local_lock
        graph = StateGraph(AgentState)
        nodes = {
            "intake": self._intake, "clarify": self._clarify, "plan": self._plan,
            "evidence": self._evidence, "evaluate": self._evaluate, "explain": self._explain,
            "await_approval": self._await_approval, "apply_decision": self._apply_decision,
        }
        for name, handler in nodes.items():
            graph.add_node(name, self._tracked_node(name, handler))
        graph.add_edge(START, "intake")
        graph.add_conditional_edges(
            "intake",
            self._after_intake,
            {"blocked": END, "clarify": "clarify", "plan": "plan"},
        )
        graph.add_edge("clarify", END)
        graph.add_edge("plan", "evidence")
        graph.add_conditional_edges(
            "evidence",
            self._is_blocked,
            {True: END, False: "evaluate"},
        )
        graph.add_conditional_edges(
            "evaluate",
            self._is_blocked,
            {True: END, False: "explain"},
        )
        graph.add_conditional_edges(
            "explain",
            self._after_explanation,
            {"await_approval": "await_approval", "done": END},
        )
        graph.add_edge("await_approval", "apply_decision")
        graph.add_edge("apply_decision", END)
        saver = checkpointer if checkpointer is not None else InMemorySaver()
        self._graph = graph.compile(checkpointer=saver)

    async def begin(self, request_id: str, requester: str, message: str) -> dict:
        validate_slug(request_id, "request_id")
        validate_slug(requester, "requester")
        if (
            not isinstance(message, str)
            or not 1 <= len(message.strip()) <= MAX_MESSAGE_LENGTH
        ):
            raise InvalidRequest(
                f"message must contain between 1 and {MAX_MESSAGE_LENGTH} characters."
            )
        message = message.strip()
        config = self._config(request_id)

        async with self._thread_lock(request_id):
            snapshot = await self._snapshot(config)
            values = snapshot.values
            if not values:
                if await self._existing_request(request_id) is not None:
                    raise RequestConflict(
                        "This ID already belongs to another purchase request."
                    )
                await self._invoke(
                    {
                        "request_id": request_id,
                        "requester": requester,
                        "message": message,
                    },
                    config,
                )
            else:
                if (values.get("requester"), values.get("message")) != (
                    requester,
                    message,
                ):
                    raise RequestConflict(
                        "This ID already belongs to a different agent submission."
                    )
                if snapshot.next and not self._is_interrupted(snapshot):
                    await self._invoke(None, config)
            return await self._view(await self._snapshot(config))

    async def status(self, request_id: str) -> dict:
        validate_slug(request_id, "request_id")
        async with self._thread_lock(request_id):
            return await self._view(await self._snapshot(self._config(request_id)))

    async def decide(self, request_id: str, actor: str, approved: bool) -> dict:
        validate_slug(request_id, "request_id")
        validate_slug(actor, "actor")
        if type(approved) is not bool:
            raise InvalidRequest("approved must be true or false.")
        decision = ApprovalDecision(actor=actor, approved=approved).model_dump()
        config = self._config(request_id)

        async with self._thread_lock(request_id):
            snapshot = await self._snapshot(config)
            values = snapshot.values
            if not values.get("request_id"):
                raise RequestNotFound("No agent submission exists for that ID.")
            if not values.get("request"):
                raise RequestConflict("The request has no approval to decide.")

            current = await self._require_request(request_id)
            self._authorize(current, actor)
            if "decision" in values:
                if values["decision"] != decision:
                    raise RequestConflict(
                        "The approver has already recorded a different decision."
                    )
                if snapshot.next:
                    await self._invoke(None, config)
            elif self._is_interrupted(snapshot):
                if current["status"] != "pending_approval":
                    # Recover a canonical decision committed before a checkpoint write.
                    await asyncio.to_thread(
                        self._workflow.decide, request_id, actor, approved
                    )
                await self._invoke(Command(resume=decision), config)
            else:
                raise RequestConflict("The request is not awaiting approval.")
            return await self._view(await self._snapshot(config))

    def _local_lock(self, request_id: str) -> asyncio.Lock:
        return self._locks[hash(request_id) % len(self._locks)]

    @staticmethod
    def _config(request_id: str) -> dict:
        return {"configurable": {"thread_id": f"procureflow-agent:{request_id}"}}

    @staticmethod
    def _is_interrupted(snapshot: StateSnapshot) -> bool:
        return any(task.interrupts for task in snapshot.tasks)

    async def _snapshot(self, config: dict) -> StateSnapshot:
        try:
            with tracing_context(enabled=False):
                return await self._graph.aget_state(config)
        except Exception:  # noqa: BLE001
            raise AgentUnavailable(
                "The workflow checkpoint is temporarily unavailable."
            ) from None

    async def _invoke(self, data: dict | Command | None, config: dict) -> None:
        try:
            request_id = config["configurable"]["thread_id"].removeprefix("procureflow-agent:")
            operation = "start" if isinstance(data, dict) else "resume"
            with self._telemetry.workflow(request_id, operation) as outcome, tracing_context(enabled=False):
                result = await self._graph.ainvoke(data, config, durability="sync")
                outcome["status"] = (result.get("request") or {}).get("status")
                outcome.update({key: result[key] for key in ("status", "failure_category", "explanation_source") if key in result})
        except (InvalidRequest, RequestNotFound, RequestConflict, UnauthorizedDecision):
            raise
        except Exception:  # noqa: BLE001
            raise AgentUnavailable(
                "The workflow could not advance. Retry with the same request ID."
            ) from None

    def _tracked_node(self, name: str, handler):
        @wraps(handler)
        async def observed(state: AgentState) -> dict:
            with self._telemetry.span(name) as outcome:
                result = await handler(state)
                outcome.update({key: result[key] for key in ("status", "failure_category", "explanation_source") if key in result})
                return result

        return observed

    async def _existing_request(self, request_id: str) -> dict | None:
        try:
            return await asyncio.to_thread(self._workflow.get, request_id)
        except RequestNotFound:
            return None
        except Exception:  # noqa: BLE001
            raise AgentUnavailable(
                "The purchase request store is temporarily unavailable."
            ) from None

    async def _require_request(self, request_id: str) -> dict:
        request = await self._existing_request(request_id)
        if request is None:
            raise AgentUnavailable("The canonical purchase request is unavailable.")
        return request

    @staticmethod
    def _authorize(request: dict, actor: str) -> None:
        if actor == request["requester"] or actor != request["approver"]:
            raise UnauthorizedDecision(
                "Only the assigned independent approver may decide."
            )

    async def _view(self, snapshot: StateSnapshot) -> dict:
        state = snapshot.values
        if not state.get("request_id"):
            raise RequestNotFound("No agent submission exists for that ID.")
        request = None
        if state.get("request"):
            request = await self._require_request(state["request_id"])
        result = request if request is not None else state
        reason = result.get("reason", "The procurement checks are in progress.")
        references = state.get("references", [])
        evidence_lines = [
            f"[{ref['citation_id']}] “{ref['quote']}”" for ref in references
        ]
        return {
            "request_id": state["request_id"],
            "requester": state["requester"],
            "status": result.get("status", "processing"),
            "reason": reason,
            "failure_category": state.get("failure_category"),
            "missing_fields": list(state.get("missing_fields", [])),
            "request": request,
            "planned_checks": list(state.get("planned_checks", [])),
            "checks": list(state.get("checks", [])),
            "evidence": [dict(item) for item in state.get("evidence", [])],
            "explanation": "\n".join([reason, *evidence_lines]),
            "explanation_source": state.get("explanation_source"),
            "explanation_references": [dict(item) for item in references],
        }

    async def _intake(self, state: AgentState) -> dict:
        try:
            with self._telemetry.span("extract_request", "llm"):
                output = await asyncio.wait_for(
                    self._model.extract(state["message"]), timeout=MODEL_TIMEOUT_SECONDS
                )
                intake = self._validate(Intake, output)
        except Exception:  # noqa: BLE001
            return {
                "status": "blocked",
                "reason": "The intake model did not produce a valid purchase request.",
                "failure_category": "llm",
            }

        fields = intake.model_dump()
        missing = [name for name, value in fields.items() if value is None]
        return {"purchase": fields, "missing_fields": missing}

    @staticmethod
    def _after_intake(state: AgentState) -> str:
        if state.get("status") == "blocked":
            return "blocked"
        if state["missing_fields"]:
            return "clarify"
        return "plan"

    @staticmethod
    async def _clarify(state: AgentState) -> dict:
        fields = ", ".join(name.replace("_", " ") for name in state["missing_fields"])
        return {
            "status": "needs_clarification",
            "reason": f"Please provide the following fields: {fields}.",
        }

    async def _plan(self, state: AgentState) -> dict:
        try:
            with self._telemetry.span("select_checks", "llm"):
                output = await asyncio.wait_for(
                    self._model.plan(dict(state["purchase"])), timeout=MODEL_TIMEOUT_SECONDS
                )
        except Exception:  # noqa: BLE001
            return {"planned_checks": [], "failure_category": "llm"}
        try:
            return {"planned_checks": list(self._validate(CheckPlan, output).checks)}
        except ValidationError:
            return {"planned_checks": [], "failure_category": "agent"}

    async def _evidence(self, state: AgentState) -> dict:
        checks = []
        evidence = []
        for tool in dict.fromkeys([*state["planned_checks"], *REQUIRED_CHECKS]):
            checks.append(tool)
            try:
                evidence.extend(await self._read_evidence(tool, state["purchase"]))
            except Exception as error:  # noqa: BLE001
                if tool in REQUIRED_CHECKS:
                    category: FailureCategory = "tool"
                    if isinstance(error, (EvidenceMismatch, ValidationError)):
                        category = "retrieval" if tool == "policy_search" else "data"
                    return {
                        "checks": checks,
                        "evidence": evidence,
                        "status": "blocked",
                        "failure_category": category,
                        "reason": f"The required {tool.replace('_', ' ')} evidence was unavailable or invalid.",
                    }
        return {"checks": checks, "evidence": evidence}

    async def _read_evidence(self, tool: ToolName, purchase: dict) -> list[dict]:
        supplier = purchase["supplier"]
        department = purchase["department"]
        arguments = {
            "supplier_lookup": {"supplier": supplier},
            "budget_lookup": {"department": department},
            "policy_search": {"query": POLICY_QUERY},
            "ontology_check": {"department": department},
        }
        with self._telemetry.span(tool, "tool"):
            result = await asyncio.wait_for(
                self._tools.call(tool, arguments[tool]), timeout=TOOL_TIMEOUT_SECONDS
            )
        if tool == "supplier_lookup":
            supplier_result = SupplierEvidence.model_validate(result)
            if supplier_result.supplier != supplier or supplier_result.approved != (
                supplier in APPROVED_SUPPLIERS
            ):
                raise EvidenceMismatch(
                    "Supplier evidence disagrees with the canonical supplier register."
                )
            references = [supplier_result]
        elif tool == "budget_lookup":
            budget_result = BudgetEvidence.model_validate(result)
            if budget_result.department != department:
                raise EvidenceMismatch("Budget evidence refers to another department.")
            references = [budget_result]
        elif tool == "ontology_check":
            ontology_result = OntologyEvidence.model_validate(result)
            if ontology_result.department != department:
                raise EvidenceMismatch(
                    "Ontology evidence refers to another department."
                )
            references = ontology_result.results
        else:
            references = PolicyEvidence.model_validate(result).results
            if not references:
                raise EvidenceMismatch("No procurement policy evidence was found.")
        return [
            {
                "source": tool,
                "citation_id": reference.citation_id,
                "quote": reference.quote,
            }
            for reference in references
        ]

    @staticmethod
    def _is_blocked(state: AgentState) -> bool:
        return state.get("status") == "blocked"

    async def _evaluate(self, state: AgentState) -> dict:
        payload = {
            **state["purchase"],
            "request_id": state["request_id"],
            "requester": state["requester"],
        }
        try:
            request = await asyncio.to_thread(self._workflow.submit, payload)
        except InvalidRequest:
            return {
                "status": "blocked",
                "reason": "The purchase details failed workflow validation.",
                "failure_category": "data",
            }
        return {"request": request}

    async def _explain(self, state: AgentState) -> dict:
        evidence = state["evidence"]
        allowed = {(item["citation_id"], item["quote"]) for item in evidence}
        fallback = {
            "references": [
                {key: item[key] for key in ("citation_id", "quote")}
                for item in evidence[:3]
            ],
            "explanation_source": "fallback",
        }
        request = state["request"]
        result = {key: request[key] for key in ("status", "reason", "policy_ids")}
        try:
            with self._telemetry.span("select_citations", "llm"):
                output = await asyncio.wait_for(
                    self._model.explain(result, [dict(item) for item in evidence]),
                    timeout=MODEL_TIMEOUT_SECONDS,
                )
                selected = self._validate(GroundedExplanation, output).references
        except Exception:  # noqa: BLE001
            selected = None
        if selected == []:
            return fallback
        if selected and all(
            (ref.citation_id, ref.quote) in allowed for ref in selected
        ):
            return {
                "references": [ref.model_dump() for ref in selected],
                "explanation_source": "model",
            }
        return {**fallback, "failure_category": state.get("failure_category", "llm")}

    @staticmethod
    def _after_explanation(state: AgentState) -> str:
        return (
            "await_approval"
            if state["request"]["status"] == "pending_approval"
            else "done"
        )

    async def _await_approval(self, state: AgentState) -> dict:
        request = state["request"]
        reply = interrupt(
            {"request_id": state["request_id"], "approver": request["approver"]}
        )
        try:
            decision = ApprovalDecision.model_validate(reply)
        except ValidationError:
            raise InvalidRequest("The saved approval decision is invalid.") from None
        self._authorize(request, decision.actor)
        return {"decision": decision.model_dump()}

    async def _apply_decision(self, state: AgentState) -> dict:
        decision = ApprovalDecision.model_validate(state["decision"])
        self._authorize(state["request"], decision.actor)
        request = await asyncio.to_thread(
            self._workflow.decide,
            state["request_id"],
            decision.actor,
            decision.approved,
        )
        return {"request": request}

    @staticmethod
    def _validate(schema: type[Output], output) -> Output:
        if isinstance(output, BaseModel):
            output = output.model_dump()
        return schema.model_validate(output)
