"""In-memory procurement workflow for synthetic demo data."""

from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
import re
from threading import Lock


APPROVED_SUPPLIERS = frozenset({"dell", "lenovo"})
DEPARTMENT_BUDGETS = {"engineering": 2_000_000, "operations": 750_000}
DEPARTMENT_APPROVERS = {
    "engineering": "engineering-manager",
    "operations": "operations-manager",
}
HIGH_VALUE_THRESHOLD_INR = 500_000

SUPPLIER_POLICY = "SUPPLIER-001"
BUDGET_POLICY = "BUDGET-001"
APPROVAL_POLICY = "APPROVAL-001"

SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


class InvalidRequest(ValueError):
    """The request or decision contains invalid input."""


class RequestNotFound(ValueError):
    """No request exists for that ID."""


class UnauthorizedDecision(ValueError):
    """The actor is not authorized to decide this request."""


class RequestConflict(ValueError):
    """The request ID or decision has already been used differently."""


def validate_slug(value: object, label: str) -> None:
    if not isinstance(value, str) or SLUG.fullmatch(value) is None:
        raise InvalidRequest(
            f"{label} must be a 1–64 character lowercase ID using letters, "
            "digits, hyphens, or underscores."
        )


@dataclass(frozen=True)
class PurchaseRequest:
    request_id: str
    requester: str
    department: str
    supplier: str
    item: str
    quantity: int
    unit_price_inr: int

    @classmethod
    def from_payload(cls, payload: dict) -> "PurchaseRequest":
        if not isinstance(payload, dict):
            raise InvalidRequest("The purchase request must be an object.")

        required = {field.name for field in fields(cls)}
        missing = required.difference(payload)
        if missing:
            raise InvalidRequest(f"Missing required fields: {', '.join(sorted(missing))}.")
        if set(payload) != required:
            raise InvalidRequest("The purchase request contains unexpected fields.")

        for label in ("request_id", "requester", "department", "supplier"):
            validate_slug(payload[label], label)
        for label in ("quantity", "unit_price_inr"):
            value = payload[label]
            if type(value) is not int or value <= 0:
                raise InvalidRequest(f"{label} must be a positive integer.")

        item = payload["item"]
        if not isinstance(item, str) or not 1 <= len(item.strip()) <= 200:
            raise InvalidRequest("item must contain between 1 and 200 characters.")
        return cls(**{**payload, "item": item.strip()})

    @property
    def total_inr(self) -> int:
        return self.quantity * self.unit_price_inr


@dataclass
class RequestRecord:
    request: PurchaseRequest
    status: str = "submitted"
    reason: str = ""
    approver: str | None = None
    order_id: str | None = None
    decision: bool | None = None
    policy_ids: list[str] = field(default_factory=list)
    audit_events: list[dict] = field(default_factory=list)

    @classmethod
    def restore(cls, document: dict) -> "RequestRecord":
        """Rehydrate the internal, version-one request document from storage."""
        return cls(**{**document, "request": PurchaseRequest.from_payload(document["request"])})

    def audit(self, event: str, actor: str, detail: str) -> None:
        self.audit_events.append(
            {
                "event": event,
                "actor": actor,
                "detail": detail,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    def transition(self, status: str, reason: str, event: str, actor: str = "workflow") -> None:
        self.status = status
        self.reason = reason
        self.audit(event, actor, reason)

    def snapshot(self) -> dict:
        return {
            **asdict(self.request),
            "total_inr": self.request.total_inr,
            "status": self.status,
            "reason": self.reason,
            "approver": self.approver,
            "order_id": self.order_id,
            "policy_ids": self.policy_ids.copy(),
            "audit_events": deepcopy(self.audit_events),
        }


class ProcureFlow:
    """Route purchase requests and create simulated orders after approval."""

    def __init__(self) -> None:
        self._budgets = DEPARTMENT_BUDGETS.copy()
        self._requests: dict[str, RequestRecord] = {}
        self._lock = Lock()

    @classmethod
    def for_transaction(cls, budgets: dict[str, int], record: RequestRecord | None) -> "ProcureFlow":
        """Apply the same rules to records locked by an external transaction."""
        workflow = cls()
        workflow._budgets = budgets.copy()
        if record is not None:
            workflow._requests[record.request.request_id] = record
        return workflow

    def storage_record(self, request_id: str) -> dict:
        """Return an internal storage snapshot, including the prior decision."""
        with self._lock:
            return asdict(self._find(request_id))

    def submit(self, payload: dict) -> dict:
        request = PurchaseRequest.from_payload(payload)
        with self._lock:
            existing = self._requests.get(request.request_id)
            if existing is not None:
                if existing.request != request:
                    raise RequestConflict("This ID already belongs to a different request.")
                return existing.snapshot()

            record = RequestRecord(request)
            record.audit("request_submitted", request.requester, "Purchase request received.")
            self._route(record)
            self._requests[request.request_id] = record
            return record.snapshot()

    def decide(self, request_id: str, actor: str, approved: bool) -> dict:
        validate_slug(actor, "actor")
        if type(approved) is not bool:
            raise InvalidRequest("approved must be true or false.")

        with self._lock:
            record = self._find(request_id)
            request = record.request
            if actor == request.requester or actor != record.approver:
                record.audit("decision_denied", actor, "The actor cannot decide this request.")
                raise UnauthorizedDecision("Only the assigned independent approver may decide.")
            if record.decision is not None:
                if record.decision != approved:
                    raise RequestConflict("The approver has already recorded a different decision.")
                return record.snapshot()

            record.decision = approved
            if not approved:
                record.transition("rejected", "The approver declined the request.", "approval_rejected", actor)
                return record.snapshot()

            record.audit("approval_granted", actor, "The approver approved the request.")
            if request.total_inr > self._budgets[request.department]:
                record.transition(
                    "rejected", "The available budget fell below the request total.", "order_blocked"
                )
                return record.snapshot()

            self._budgets[request.department] -= request.total_inr
            record.order_id = f"po-{request.request_id}"
            record.transition("ordered", "Simulated purchase order created.", "purchase_order_created")
            return record.snapshot()

    def get(self, request_id: str) -> dict:
        with self._lock:
            return self._find(request_id).snapshot()

    def list_requests(self) -> list[dict]:
        with self._lock:
            return [record.snapshot() for record in self._requests.values()]

    def available_budget(self, department: str) -> int | None:
        """Read available whole rupees for an advisory budget check."""
        validate_slug(department, "department")
        with self._lock:
            return self._budgets.get(department)

    def _find(self, request_id: str) -> RequestRecord:
        validate_slug(request_id, "request_id")
        record = self._requests.get(request_id)
        if record is None:
            raise RequestNotFound("No purchase request exists for that ID.")
        return record

    def _route(self, record: RequestRecord) -> None:
        request = record.request
        record.policy_ids.append(SUPPLIER_POLICY)
        if request.supplier not in APPROVED_SUPPLIERS:
            record.transition("escalated", "The supplier is not approved.", "request_escalated")
            return

        record.policy_ids.append(BUDGET_POLICY)
        available = self._budgets.get(request.department)
        if available is None:
            record.transition("escalated", "The department has no budget configuration.", "request_escalated")
            return
        if request.total_inr > available:
            record.transition("rejected", "The request exceeds the available budget.", "request_rejected")
            return

        record.policy_ids.append(APPROVAL_POLICY)
        approver = DEPARTMENT_APPROVERS[request.department]
        if request.total_inr >= HIGH_VALUE_THRESHOLD_INR:
            approver = "finance-director"
        if approver == request.requester:
            record.transition("escalated", "An independent approver is required.", "request_escalated")
            return
        record.approver = approver
        record.transition("pending_approval", "Waiting for the assigned approver.", "approval_requested")
