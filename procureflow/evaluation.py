"""Run a small, reproducible suite against fresh synthetic workflows."""

from .workflow import InvalidRequest, ProcureFlow, RequestConflict, UnauthorizedDecision


SAMPLE_REQUEST = {
    "request_id": "engineering-laptops",
    "requester": "employee-demo",
    "department": "engineering",
    "supplier": "dell",
    "item": "Laptop",
    "quantity": 20,
    "unit_price_inr": 75_000,
}


def evaluate() -> dict:
    cases = []

    def record(name: str, expected: object, actual: object) -> None:
        cases.append({"case": name, "expected": expected, "actual": actual, "pass": expected == actual})

    workflow = ProcureFlow()
    submitted = workflow.submit(SAMPLE_REQUEST)
    record("eligible request", "pending_approval", submitted["status"])
    record("high-value approval routing", "finance-director", submitted["approver"])
    record("no order before approval", None, submitted["order_id"])

    denied = False
    try:
        workflow.decide(SAMPLE_REQUEST["request_id"], "engineering-manager", True)
    except UnauthorizedDecision:
        denied = True
    unauthorized_order = workflow.get(SAMPLE_REQUEST["request_id"])["order_id"]
    record("unauthorized approval denied", [True, None], [denied, unauthorized_order])

    order = workflow.decide(SAMPLE_REQUEST["request_id"], "finance-director", True)
    record("authorized decision creates order", "ordered", order["status"])
    replayed = workflow.decide(SAMPLE_REQUEST["request_id"], "finance-director", True)
    record("decision retry preserves order and audit", True, order == replayed)

    workflow = ProcureFlow()
    workflow.submit(SAMPLE_REQUEST)
    declined = workflow.decide(SAMPLE_REQUEST["request_id"], "finance-director", False)
    record("human rejection creates no order", ["rejected", None], [declined["status"], declined["order_id"]])

    over_budget = ProcureFlow().submit({**SAMPLE_REQUEST, "quantity": 40})
    record("insufficient budget", "rejected", over_budget["status"])
    unapproved = ProcureFlow().submit({**SAMPLE_REQUEST, "supplier": "unknown-supplier"})
    record("unapproved supplier", "escalated", unapproved["status"])

    workflow = ProcureFlow()
    routine_request = {**SAMPLE_REQUEST, "quantity": 1}
    routine = workflow.submit(routine_request)
    record("routine approval routing", "engineering-manager", routine["approver"])
    record("submission retry preserves request and audit", True, routine == workflow.submit(routine_request))

    conflict = False
    try:
        workflow.submit({**routine_request, "quantity": 2})
    except RequestConflict:
        conflict = True
    record("request ID cannot be reused for changed details", True, conflict)

    invalid = False
    try:
        workflow.submit({**SAMPLE_REQUEST, "quantity": 0})
    except InvalidRequest:
        invalid = True
    record("invalid purchase quantity", True, invalid)

    return {
        "suite": "synthetic workflow checks",
        "cases": len(cases),
        "passed": sum(case["pass"] for case in cases),
        "unauthorized_approval_attempts": 1,
        "unauthorized_orders": int(unauthorized_order is not None),
        "results": cases,
    }
