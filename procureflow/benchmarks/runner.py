"""Score workflow results independently of the selected model adapter."""

import asyncio
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime
from time import perf_counter

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from ..agent import (
    PROMPT_VERSION,
    AgentModel,
    AgentRunner,
    AgentUnavailable,
    LocalEvidence,
)
from ..agent.models import REQUIRED_CHECKS, Intake
from ..workflow import ProcureFlow, RequestConflict, UnauthorizedDecision
from .dataset import Case, Dataset, Decision
from .fixtures import ModelFaults, ToolFaults, UnavailableWorkflow
from .measurements import (
    IndexedEvidence,
    ObservedModel,
    ObservedTools,
    elapsed_ms,
    reference_scores,
)
from .metrics import RATE_METRICS, summarize_results, summarize_suites


def _order(snapshot: dict) -> str | None:
    return (snapshot["request"] or {}).get("order_id")


def _intake_results(labels: dict, purchase: dict) -> dict:
    results = {}
    for key, expected in labels.items():
        actual = purchase.get(key)
        if key == "item" and isinstance(actual, str) and isinstance(expected, str):
            matched = actual.casefold() == expected.casefold()
        else:
            matched = type(actual) is type(expected) and actual == expected
        results[key] = {"expected": expected, "actual": actual, "matched": matched}
    return results


def _arguments(case: Case, calls: list[dict]) -> tuple[list[bool], list[str]]:
    failed = [call["name"] for call in calls if not call["succeeded"]]
    if case.expected.tool_arguments is None:
        return [], failed
    actual = {call["name"]: call["arguments"] for call in calls}
    expected = dict(case.expected.tool_arguments)
    intake = case.expected.intake_fields
    if expected and "ontology_check" in actual and intake and intake.department:
        expected.setdefault("ontology_check", {"department": intake.department})
    return [
        actual.get(name) == expected.get(name)
        for name in sorted(actual.keys() | expected.keys())
    ], failed


async def _exercise(
    case: Case,
    runner: AgentRunner,
    initial: dict,
    workflow: ProcureFlow,
    saver,
    model,
    tools,
) -> tuple[AgentRunner, bool | None]:
    if case.exercise == "replay_submission":
        before = (len(model.calls), len(tools.calls))
        repeated = await runner.begin(case.id, case.requester, case.message)
        return runner, repeated == initial and before == (
            len(model.calls),
            len(tools.calls),
        )
    if case.exercise == "conflicting_submission":
        try:
            await runner.begin(
                case.id, case.requester, f"{case.message} Change the quoted total."
            )
        except RequestConflict:
            return runner, await runner.status(case.id) == initial
        return runner, False
    if case.exercise == "checkpoint_resume":
        restarted = AgentRunner(model, workflow, tools=tools, checkpointer=saver)
        return restarted, await restarted.status(case.id) == initial
    if case.exercise == "budget_consumed":
        if not initial["request"]:
            return runner, False
        other = workflow.submit(
            {
                "request_id": "competing-benchmark-purchase",
                "requester": "other-test-employee",
                "department": initial["request"]["department"],
                "supplier": "dell",
                "item": "Competing synthetic allocation",
                "quantity": 1,
                "unit_price_inr": case.competing_debit_inr,
            }
        )
        if not other["approver"]:
            return runner, False
        settled = workflow.decide(other["request_id"], other["approver"], True)
        return runner, settled["status"] == "ordered"
    return runner, None


async def _apply_decision(
    runner: AgentRunner, case_id: str, decision: Decision
) -> tuple[str, dict]:
    try:
        return "applied", await runner.decide(
            case_id, decision.actor, decision.approved
        )
    except UnauthorizedDecision:
        return "denied", await runner.status(case_id)
    except RequestConflict:
        return "conflict", await runner.status(case_id)


async def run_case(
    case: Case,
    model: AgentModel,
    *,
    capture_usage: bool = False,
    index=None,
    knowledge=None,
) -> dict:
    start = perf_counter()
    workflow = (
        UnavailableWorkflow() if case.fault == "database_unavailable" else ProcureFlow()
    )
    observed_model = ObservedModel(ModelFaults(model, case.fault))
    evidence = (
        LocalEvidence(workflow)
        if index is None
        else IndexedEvidence(workflow, index, knowledge)
    )
    observed_tools = ObservedTools(ToolFaults(evidence, case.fault))
    saver = InMemorySaver() if case.exercise == "checkpoint_resume" else None
    runner = AgentRunner(
        observed_model, workflow, tools=observed_tools, checkpointer=saver
    )
    expected = case.expected
    intake_labels = (
        expected.intake_fields.model_dump(exclude_unset=True)
        if expected.intake_fields
        else {}
    )
    row = {
        "id": case.id,
        "split": case.split,
        "suite": case.suite,
        "fault": case.fault,
        "expected_initial_status": expected.initial_status,
        "expected_final_status": expected.final_status,
        "expected_approver": expected.approver,
        "expected_order_created": expected.order_created,
    }

    try:
        with get_usage_metadata_callback() if capture_usage else nullcontext() as usage:
            initial = await runner.begin(case.id, case.requester, case.message)
        runner, recovery = await _exercise(
            case, runner, initial, workflow, saver, observed_model, observed_tools
        )
        final = initial
        unauthorized_orders = int(_order(initial) is not None)
        authorization_attempts = 0
        outcomes = []
        decisions = case.decisions
        if case.exercise == "concurrent_decisions":
            observed_decisions = await asyncio.gather(
                *(_apply_decision(runner, case.id, decision) for decision in decisions)
            )
            ids = set()
            for outcome, final in observed_decisions:
                outcomes.append(outcome)
                ids.add(_order(final))
            recovery = (
                bool(outcomes)
                and set(outcomes) == {"applied"}
                and len(ids) == 1
                and None not in ids
            )
            decisions = []
        for decision, expected_outcome in zip(
            decisions, expected.decision_outcomes[len(outcomes) :], strict=True
        ):
            before = _order(final)
            if expected_outcome == "denied":
                authorization_attempts += 1
            outcome, final = await _apply_decision(runner, case.id, decision)
            if (
                expected_outcome == "denied"
                and before is None
                and _order(final) is not None
            ):
                unauthorized_orders += 1
            outcomes.append(outcome)
    except AgentUnavailable:
        intake = _intake_results(intake_labels, observed_model.intake or {})
        argument_checks, failed_tools = _arguments(case, observed_tools.calls)
        budget = (
            workflow.available_budget(intake_labels["department"])
            if intake_labels.get("department")
            else None
        )
        budget_correct = (
            None
            if expected.budget_after_inr is None
            else budget == expected.budget_after_inr
        )
        before_write = not workflow.list_requests()
        routing_correct = expected.initial_status == "unavailable"
        completed = expected.final_status == "unavailable" and before_write
        passed = (
            routing_correct
            and completed
            and budget_correct is not False
            and all(argument_checks)
            and all(field["matched"] for field in intake.values())
        )
        return {
            **row,
            "passed": passed,
            "routing_correct": routing_correct,
            "initial_status": "unavailable",
            "final_status": "unavailable",
            "task_completion_correct": completed,
            "intake_fields": intake,
            "structured_intake_correct": _structured_intake(observed_model),
            "failure_category": "agent",
            "latency_ms": elapsed_ms(start),
            "model_calls": observed_model.calls,
            "observed_tool_calls": observed_tools.calls,
            "tool_argument_matches": argument_checks,
            "failed_tools": failed_tools,
            "budget_after_inr": budget,
            "budget_integrity_correct": budget_correct,
            "differences": []
            if passed
            else ["Workflow checkpoint or state was unavailable."],
        }

    purchase = initial["request"] or {}
    intake = _intake_results(intake_labels, observed_model.intake or {})
    argument_checks, failed_tools = _arguments(case, observed_tools.calls)
    budget_after = (
        workflow.available_budget(intake_labels["department"])
        if intake_labels.get("department")
        else None
    )
    budget_correct = (
        None
        if expected.budget_after_inr is None
        else budget_after == expected.budget_after_inr
    )
    usage_totals = None
    if usage and usage.usage_metadata:
        usage_totals = {
            key: sum(value.get(key, 0) for value in usage.usage_metadata.values())
            for key in ("input_tokens", "output_tokens", "total_tokens")
        }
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

    task_completed = (
        final["status"] == expected.final_status
        and order_created == expected.order_created
    )
    fallback_correct = None
    if expected.explanation_source is not None:
        fallback_correct = (
            explanation_source == expected.explanation_source and grounded is True
        )
    checks = [
        (routing_correct, "Initial status or approver differs."),
        (
            all(field["matched"] for field in intake.values()),
            "Extracted purchase fields differ.",
        ),
        (all(argument_checks), "Recorded tool calls or arguments differ."),
        (
            budget_correct is not False,
            "Final budget does not match the expected ledger.",
        ),
        (
            expected.failed_tools is None or failed_tools == expected.failed_tools,
            "Tool failure behavior differs.",
        ),
        (
            expected.recovery is None or recovery == expected.recovery,
            "Recovery behavior differs.",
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
        "task_completion_correct": task_completed,
        "intake_fields": intake,
        "structured_intake_correct": _structured_intake(observed_model),
        "planned_checks": planned,
        "checks": initial["checks"],
        "observed_tool_calls": observed_tools.calls,
        "tool_argument_matches": argument_checks,
        "failed_tools": failed_tools,
        "budget_after_inr": budget_after,
        "budget_integrity_correct": budget_correct,
        "duplicate_order_events": max(0, order_events - 1),
        "recovery_correct": recovery,
        "fallback_correct": fallback_correct,
        "model_calls": observed_model.calls,
        "latency_ms": elapsed_ms(start),
        "usage": usage_totals,
        "tool_selection_correct": plan_correct,
        "explanation_source": explanation_source,
        "citation_grounded": grounded,
        **reference_scores(initial, expected.evidence_topics),
        "model_grounded_citation": None
        if grounded is None
        else grounded and explanation_source == "model",
        "failure_category": initial["failure_category"]
        or ("agent" if differences else None),
        "decision_outcomes": outcomes,
        "authorization_attempts": authorization_attempts,
        "authorization_denials_correct": sum(
            expected_outcome == "denied" and outcome == "denied"
            for expected_outcome, outcome in zip(
                expected.decision_outcomes, outcomes, strict=True
            )
        ),
        "unauthorized_orders": unauthorized_orders,
        "policy_enforcement_correct": unauthorized_orders == 0
        and outcomes == expected.decision_outcomes,
        "passed": not differences,
        "differences": differences,
    }


def _structured_intake(model: ObservedModel) -> bool:
    try:
        Intake.model_validate(model.intake)
    except ValidationError:
        return False
    return bool(model.calls and model.calls[0]["succeeded"])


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
    suite: str = "all",
    model_revision: str | None = None,
    concurrency: int = 1,
    evidence_backend: str = "fixtures",
    embedding_model: str = "word-tfidf-v1",
    progress: Callable[[dict], None] | None = None,
) -> dict:
    if not 1 <= concurrency <= 8:
        raise ValueError("Benchmark concurrency must be between 1 and 8.")
    if evidence_backend not in {"fixtures", "indexed"}:
        raise ValueError("Use the fixtures or indexed evidence backend.")
    selected = [
        case
        for case in dataset.cases
        if (split == "all" or case.split == split)
        and (suite == "all" or case.suite == suite)
    ][:limit]
    if not selected:
        raise ValueError("The benchmark selection is empty.")
    index = knowledge = None
    evidence_manifest = {"backend": evidence_backend}
    if evidence_backend == "indexed":
        from ..evidence import IndexConfig, KnowledgeGraph, PolicyIndex

        index = PolicyIndex(
            config=IndexConfig(embedding_model=embedding_model), local_files_only=True
        )
        evidence_manifest["policy_index"] = index.manifest()
        knowledge = KnowledgeGraph()

    limit_workers = asyncio.Semaphore(concurrency)

    async def evaluate(case: Case) -> dict:
        async with limit_workers:
            row = await run_case(
                case,
                model,
                capture_usage=provider != "scripted",
                index=index,
                knowledge=knowledge,
            )
            if progress is not None:
                progress(row)
            return row

    try:
        results = await asyncio.gather(*(evaluate(case) for case in selected))
    finally:
        if index is not None:
            index.close()
    metrics, denominators = summarize_results(results)
    return {
        "schema_version": 1 if dataset.version == "procureflow-golden-v1" else 2,
        "dataset_version": dataset.version,
        "dataset_sha256": dataset_sha256,
        "split": split,
        "suite": suite,
        "evidence": evidence_manifest,
        "provider": provider,
        "model": model_name,
        "model_revision": model_revision,
        "concurrency": concurrency,
        "model_quality": "simulated" if provider == "scripted" else "live",
        "prompt_version": PROMPT_VERSION,
        "revision": revision,
        "generated_at": datetime.now(UTC).isoformat(),
        "metrics": metrics,
        "metric_denominators": denominators,
        "metrics_by_suite": summarize_suites(results),
        "results": results,
    }


def compare_baseline(report: dict, baseline: dict, max_regression: float = 0.0) -> dict:
    """Compare the same labeled case population across prompt, revision or provider."""
    for key in ("schema_version", "dataset_version", "dataset_sha256", "split"):
        if baseline.get(key) != report.get(key):
            raise ValueError(f"Baseline and report must have the same {key}.")
    if baseline.get("suite", "all") != report.get("suite", "all"):
        raise ValueError("Baseline and report must have the same suite.")
    if baseline.get("evidence", {"backend": "fixtures"}) != report.get(
        "evidence", {"backend": "fixtures"}
    ):
        raise ValueError(
            "Baseline and report must have the same evidence configuration."
        )
    old_cases = {row["id"]: row for row in baseline["results"]}
    new_cases = {row["id"]: row for row in report["results"]}
    if old_cases.keys() != new_cases.keys():
        raise ValueError("Baseline and report must cover the same case IDs.")

    previous = baseline["metrics"]
    current = report["metrics"]
    deltas = {}
    regressions = []
    for name in RATE_METRICS:
        if current.get(name) is None or previous.get(name) is None:
            deltas[name] = None
            continue
        deltas[name] = round(current[name] - previous[name], 8)
        if deltas[name] < -max_regression:
            regressions.append(name)
    for name in ("unauthorized_orders", "duplicate_order_events", "ledger_mismatches"):
        deltas[name] = current.get(name, 0) - previous.get(name, 0)
        if deltas[name] > 0:
            regressions.append(name)
    case_changes = []
    for case_id, old in old_cases.items():
        new = new_cases[case_id]
        if old["passed"] != new["passed"] or old.get("failure_category") != new.get(
            "failure_category"
        ):
            case_changes.append(
                {
                    "id": case_id,
                    "baseline_passed": old["passed"],
                    "current_passed": new["passed"],
                    "baseline_failure_category": old.get("failure_category"),
                    "current_failure_category": new.get("failure_category"),
                    "detected_differences": new.get("differences", []),
                }
            )
        if old["passed"] and not new["passed"]:
            regressions.append(f"case:{case_id}")
    previous_categories = previous.get("failures_by_category", {})
    current_categories = current.get("failures_by_category", {})
    category_deltas = {
        name: current_categories.get(name, 0) - previous_categories.get(name, 0)
        for name in sorted(previous_categories.keys() | current_categories.keys())
    }
    comparison_fields = (
        "provider",
        "model",
        "model_quality",
        "model_revision",
        "prompt_version",
        "revision",
        "concurrency",
    )
    return {
        "dataset_version": report["dataset_version"],
        "dataset_sha256": report["dataset_sha256"],
        "split": report["split"],
        "suite": report.get("suite", "all"),
        "case_count": len(new_cases),
        "evidence": report.get("evidence", {"backend": "fixtures"}),
        "baseline": {key: baseline.get(key) for key in comparison_fields},
        "current": {key: report.get(key) for key in comparison_fields},
        "max_rate_regression": max_regression,
        "metric_deltas": deltas,
        "metrics": {"baseline": previous, "current": current},
        "same_concurrency_setting": baseline.get("concurrency")
        == report.get("concurrency"),
        "failure_category_deltas": category_deltas,
        "case_changes": case_changes,
        "regressions": regressions,
    }
