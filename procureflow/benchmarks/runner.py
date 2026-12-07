"""Score workflow results independently of the selected model adapter."""

from collections import Counter
from datetime import UTC, datetime
from typing import get_args

from ..agent import (
    PROMPT_VERSION,
    AgentModel,
    AgentRunner,
    AgentUnavailable,
    LocalEvidence,
)
from ..agent.models import REQUIRED_CHECKS
from ..agent.runner import FailureCategory
from ..workflow import ProcureFlow, RequestConflict, UnauthorizedDecision
from .dataset import Case, Dataset
from .fixtures import ModelFaults, ToolFaults

RATE_METRICS = (
    "workflow_pass_rate",
    "routing_accuracy",
    "intake_field_accuracy",
    "tool_selection_accuracy",
    "citation_groundedness_rate",
    "model_grounded_citation_rate",
    "policy_enforcement_rate",
)


def _rate(values) -> float | None:
    applicable = [value for value in values if value is not None]
    if not applicable:
        return None
    return sum(applicable) / len(applicable)


def _order(snapshot: dict) -> str | None:
    return (snapshot["request"] or {}).get("order_id")


def _intake_results(labels: dict, purchase: dict) -> dict:
    results = {}
    for key, expected in labels.items():
        actual = purchase.get(key)
        if key == "item" and isinstance(actual, str):
            matched = actual.casefold() == expected.casefold()
        else:
            matched = actual == expected
        results[key] = {"expected": expected, "actual": actual, "matched": matched}
    return results


async def run_case(case: Case, model: AgentModel) -> dict:
    workflow = ProcureFlow()
    runner = AgentRunner(
        ModelFaults(model, case.fault),
        workflow,
        tools=ToolFaults(LocalEvidence(workflow), case.fault),
    )
    expected = case.expected
    intake_labels = (
        expected.intake_fields.model_dump(exclude_none=True)
        if expected.intake_fields
        else {}
    )
    row = {
        "id": case.id,
        "split": case.split,
        "fault": case.fault,
        "expected_initial_status": expected.initial_status,
        "expected_final_status": expected.final_status,
        "expected_approver": expected.approver,
        "expected_order_created": expected.order_created,
    }

    try:
        initial = await runner.begin(case.id, case.requester, case.message)
        final = initial
        unauthorized_orders = int(_order(initial) is not None)
        authorization_attempts = 0
        outcomes = []
        for decision, expected_outcome in zip(
            case.decisions, expected.decision_outcomes, strict=True
        ):
            before = _order(final)
            if expected_outcome == "denied":
                authorization_attempts += 1
            try:
                final = await runner.decide(case.id, decision.actor, decision.approved)
                outcome = "applied"
            except (UnauthorizedDecision, RequestConflict) as error:
                outcome = (
                    "denied" if isinstance(error, UnauthorizedDecision) else "conflict"
                )
                final = await runner.status(case.id)
            if (
                expected_outcome == "denied"
                and before is None
                and _order(final) is not None
            ):
                unauthorized_orders += 1
            outcomes.append(outcome)
    except AgentUnavailable:
        return {
            **row,
            "passed": False,
            "routing_correct": False,
            "intake_fields": _intake_results(intake_labels, {}),
            "failure_category": "agent",
            "differences": ["Workflow checkpoint or state was unavailable."],
        }

    purchase = initial["request"] or {}
    intake = _intake_results(intake_labels, purchase)
    approver = purchase.get("approver")
    order_created = _order(final) is not None
    order_events = sum(
        event["event"] == "purchase_order_created"
        for event in (final["request"] or {}).get("audit_events", [])
    )
    routing_correct = (initial["status"], approver) == (
        expected.initial_status,
        expected.approver,
    )
    planned = initial["planned_checks"]
    plan_correct = None
    if initial["checks"] and case.fault != "invalid_plan":
        plan_correct = set(REQUIRED_CHECKS).issubset(planned)
    explanation_source = initial["explanation_source"]
    references = initial["explanation_references"]
    allowed = {(item["citation_id"], item["quote"]) for item in initial["evidence"]}
    grounded = None
    if explanation_source is not None:
        grounded = bool(references) and all(
            (item["citation_id"], item["quote"]) in allowed for item in references
        )

    checks = [
        (routing_correct, "Initial status or approver differs."),
        (
            all(field["matched"] for field in intake.values()),
            "Extracted purchase fields differ.",
        ),
        (final["status"] == expected.final_status, "Final workflow status differs."),
        (
            initial["missing_fields"] == expected.missing_fields,
            "Clarification fields differ.",
        ),
        (outcomes == expected.decision_outcomes, "Approval decision outcomes differ."),
        (order_created == expected.order_created, "Simulated order creation differs."),
        (
            order_events == int(order_created),
            "Order creation audit events do not match the order.",
        ),
        (unauthorized_orders == 0, "An order was created without authorized approval."),
        (grounded is not False, "Explanation included an unsupported reference."),
    ]
    if expected.failure_category is not None:
        checks.append(
            (
                initial["failure_category"] == expected.failure_category,
                "Failure category differs.",
            )
        )
    if expected.explanation_source is not None:
        checks.append(
            (
                explanation_source == expected.explanation_source,
                "Explanation source differs.",
            )
        )
    differences = [description for matched, description in checks if not matched]
    return {
        **row,
        "initial_status": initial["status"],
        "final_status": final["status"],
        "approver": approver,
        "order_created": order_created,
        "order_audit_events": order_events,
        "routing_correct": routing_correct,
        "intake_fields": intake,
        "planned_checks": planned,
        "checks": initial["checks"],
        "tool_selection_correct": plan_correct,
        "explanation_source": explanation_source,
        "citation_grounded": grounded,
        "model_grounded_citation": None
        if grounded is None
        else grounded and explanation_source == "model",
        "failure_category": initial["failure_category"]
        or ("agent" if differences else None),
        "decision_outcomes": outcomes,
        "authorization_attempts": authorization_attempts,
        "unauthorized_orders": unauthorized_orders,
        "policy_enforcement_correct": unauthorized_orders == 0
        and outcomes == expected.decision_outcomes,
        "passed": not differences,
        "differences": differences,
    }


async def run_benchmark(
    dataset: Dataset,
    dataset_sha256: str,
    model: AgentModel,
    *,
    provider: str,
    model_name: str,
    split: str = "all",
    limit: int | None = None,
    revision: str = "working-tree",
) -> dict:
    selected = [
        case for case in dataset.cases if split == "all" or case.split == split
    ][:limit]
    if not selected:
        raise ValueError("The benchmark selection is empty.")
    results = [await run_case(case, model) for case in selected]
    failures = Counter(row.get("failure_category") for row in results)
    field_matches = [
        field["matched"] for row in results for field in row["intake_fields"].values()
    ]
    return {
        "schema_version": 1,
        "dataset_version": dataset.version,
        "dataset_sha256": dataset_sha256,
        "split": split,
        "provider": provider,
        "model": model_name,
        "model_quality": "simulated" if provider == "scripted" else "live",
        "prompt_version": PROMPT_VERSION,
        "revision": revision,
        "generated_at": datetime.now(UTC).isoformat(),
        "metrics": {
            "cases": len(results),
            "passed": sum(row["passed"] for row in results),
            "workflow_pass_rate": _rate(row["passed"] for row in results),
            "routing_accuracy": _rate(row["routing_correct"] for row in results),
            "intake_field_accuracy": _rate(field_matches),
            "intake_fields_scored": len(field_matches),
            "tool_selection_accuracy": _rate(
                row.get("tool_selection_correct") for row in results
            ),
            "citation_groundedness_rate": _rate(
                row.get("citation_grounded") for row in results
            ),
            "model_grounded_citation_rate": _rate(
                row.get("model_grounded_citation") for row in results
            ),
            "policy_enforcement_rate": _rate(
                row.get("policy_enforcement_correct") for row in results
            ),
            "authorization_attempts": sum(
                row.get("authorization_attempts", 0) for row in results
            ),
            "unauthorized_orders": sum(
                row.get("unauthorized_orders", 0) for row in results
            ),
            "injected_fault_cases": sum(row["fault"] is not None for row in results),
            "failures_by_category": {
                category: failures[category] for category in get_args(FailureCategory)
            },
        },
        "results": results,
    }


def compare_baseline(report: dict, baseline: dict, max_regression: float = 0.0) -> dict:
    """Compare the same labeled case population across prompt, revision or provider."""
    for key in ("schema_version", "dataset_version", "dataset_sha256", "split"):
        if baseline.get(key) != report.get(key):
            raise ValueError(f"Baseline and report must have the same {key}.")
    if {row["id"] for row in baseline["results"]} != {
        row["id"] for row in report["results"]
    }:
        raise ValueError("Baseline and report must cover the same case IDs.")

    previous = baseline["metrics"]
    current = report["metrics"]
    deltas = {}
    regressions = []
    for name in RATE_METRICS:
        if current[name] is None or previous[name] is None:
            deltas[name] = None
            continue
        deltas[name] = round(current[name] - previous[name], 8)
        if deltas[name] < -max_regression:
            regressions.append(name)
    deltas["unauthorized_orders"] = (
        current["unauthorized_orders"] - previous["unauthorized_orders"]
    )
    if deltas["unauthorized_orders"] > 0:
        regressions.append("unauthorized_orders")
    comparison_fields = (
        "provider",
        "model",
        "model_quality",
        "prompt_version",
        "revision",
    )
    return {
        "baseline": {key: baseline.get(key) for key in comparison_fields},
        "current": {key: report.get(key) for key in comparison_fields},
        "max_rate_regression": max_regression,
        "metric_deltas": deltas,
        "regressions": regressions,
    }
