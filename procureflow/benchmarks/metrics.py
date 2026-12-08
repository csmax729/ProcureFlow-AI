"""Aggregate actual recorded observations with the denominators used for each rate."""

from collections import Counter
from typing import get_args

from ..agent.runner import FailureCategory
from .measurements import latency_summary

CASE_RATES = {
    "workflow_pass_rate": "passed",
    "routing_accuracy": "routing_correct",
    "workflow_completion_rate": "task_completion_correct",
    "tool_selection_accuracy": "tool_selection_correct",
    "evidence_sufficiency_rate": "evidence_sufficient",
    "explanation_completeness_rate": "explanation_complete",
    "factual_consistency_rate": "factual_consistency",
    "structured_intake_rate": "structured_intake_correct",
    "budget_integrity_rate": "budget_integrity_correct",
    "citation_groundedness_rate": "citation_grounded",
    "model_grounded_citation_rate": "model_grounded_citation",
    "policy_enforcement_rate": "policy_enforcement_correct",
    "failure_recovery_rate": "recovery_correct",
    "fallback_correctness_rate": "fallback_correct",
}
RATE_METRICS = (
    *CASE_RATES,
    "intake_field_accuracy",
    "tool_argument_accuracy",
    "evidence_relevance",
    "authorization_enforcement_rate",
)


def summarize_results(results: list[dict]) -> tuple[dict, dict]:
    failures = Counter(row.get("failure_category") for row in results)
    field_matches = [
        field["matched"] for row in results for field in row["intake_fields"].values()
    ]
    model_calls = [call for row in results for call in row.get("model_calls", [])]
    authorization_observed = [
        row for row in results if "authorization_denials_correct" in row
    ]
    auth_attempts = sum(row["authorization_attempts"] for row in authorization_observed)
    auth_correct = sum(
        row["authorization_denials_correct"] for row in authorization_observed
    )
    token_rows = [row["usage"] for row in results if row.get("usage")]
    reference_vectors = {
        name: [match for row in results for match in row.get(key, [])]
        for name, key in {
            "tool_argument_accuracy": "tool_argument_matches",
            "evidence_relevance": "relevant_references",
        }.items()
    }
    vectors = {
        **{rate: [row.get(key) for row in results] for rate, key in CASE_RATES.items()},
        **reference_vectors,
        "intake_field_accuracy": field_matches,
        "authorization_enforcement_rate": [True] * auth_correct
        + [False] * (auth_attempts - auth_correct),
        "fallback_rate": [
            row["explanation_source"] == "fallback"
            for row in results
            if row.get("explanation_source")
        ],
        "model_call_failure_rate": [not call["succeeded"] for call in model_calls],
        "case_failure_category_rate": [
            row.get("failure_category") is not None for row in results
        ],
        "unsupported_claim_rate": [],
    }
    denominators = {}
    rates = {}
    for name, values in vectors.items():
        applicable = [value for value in values if value is not None]
        numerator = sum(applicable)
        denominator = len(applicable)
        denominators[name] = {"numerator": numerator, "denominator": denominator}
        rates[name] = numerator / denominator if denominator else None

    return {
        **rates,
        "cases": len(results),
        "passed": sum(row["passed"] for row in results),
        "intake_fields_scored": len(field_matches),
        "authorization_attempts": sum(
            row.get("authorization_attempts", 0) for row in results
        ),
        "unauthorized_orders": sum(
            row.get("unauthorized_orders", 0) for row in results
        ),
        "duplicate_order_events": sum(
            max(0, row.get("order_audit_events", 0) - 1) for row in results
        ),
        "ledger_mismatches": sum(
            row.get("budget_integrity_correct") is False for row in results
        ),
        "injected_fault_cases": sum(row["fault"] is not None for row in results),
        "recovery_cases": sum(
            row.get("recovery_correct") is not None for row in results
        ),
        "failures_by_category": {
            category: failures[category] for category in get_args(FailureCategory)
        },
        "model_response_latency": latency_summary(
            [call["latency_ms"] for call in model_calls]
        ),
        "workflow_latency": latency_summary(
            [row["latency_ms"] for row in results if "latency_ms" in row]
        ),
        "token_usage": {
            "observed_cases": len(token_rows),
            **{
                key: sum(row[key] for row in token_rows) if token_rows else None
                for key in ("input_tokens", "output_tokens", "total_tokens")
            },
        },
    }, denominators


def refresh_summary(report: dict, dataset, digest: str) -> dict:
    """Refresh derived metrics from saved observations without rerunning a model."""
    if (
        report["dataset_sha256"] != digest
        or report["dataset_version"] != dataset.version
    ):
        raise ValueError(
            "The saved observations must match the selected golden dataset."
        )
    cases = {case.id: case for case in dataset.cases}
    for row in report["results"]:
        case = cases[row["id"]]
        if "task_completion_correct" not in row and "final_status" in row:
            row["task_completion_correct"] = (
                row["final_status"] == case.expected.final_status
                and row.get("order_created", False) == case.expected.order_created
            )
        if "authorization_denials_correct" not in row and "decision_outcomes" in row:
            row["authorization_denials_correct"] = sum(
                expected == actual == "denied"
                for expected, actual in zip(
                    case.expected.decision_outcomes,
                    row["decision_outcomes"],
                    strict=True,
                )
            )
        if (
            row.get("initial_status") == "blocked"
            and row.get("failure_category") == "llm"
        ):
            row["structured_intake_correct"] = False
        row.setdefault("suite", case.suite)
    metrics, denominators = summarize_results(report["results"])
    return {
        **report,
        "metrics": metrics,
        "metric_denominators": denominators,
        "metrics_by_suite": summarize_suites(report["results"]),
    }


def summarize_suites(results: list[dict]) -> dict:
    summaries = {}
    for suite in ("model", "fault"):
        rows = [row for row in results if row["suite"] == suite]
        if rows:
            metrics, denominators = summarize_results(rows)
            summaries[suite] = {"metrics": metrics, "metric_denominators": denominators}
    return summaries
