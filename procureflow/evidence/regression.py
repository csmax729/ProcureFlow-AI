"""Compare measured policy retrieval runs on identical inputs."""

import json

from .embeddings import LEXICAL_MODELS

RUN_IDENTITY = ("schema_version", "dataset_sha256", "split", "top_k")
CONFIG_METRICS = (
    "mean_recall", "mean_precision", "mrr", "hit_rate", "ndcg",
    "citation_correctness", "no_answer_accuracy",
)
CASE_METRICS = ("recall", "precision", "reciprocal_rank", "hit", "ndcg")


def compare_reports(baseline: dict, candidate: dict) -> dict:
    for field in RUN_IDENTITY:
        if baseline.get(field) is None or baseline[field] != candidate.get(field):
            raise ValueError(f"Retrieval reports have different {field} values.")

    baseline_rows = {
        json.dumps(row["configuration"], sort_keys=True): row for row in baseline["configurations"]
    }
    candidate_rows = {
        json.dumps(row["configuration"], sort_keys=True): row for row in candidate["configurations"]
    }
    if not candidate_rows or len(candidate_rows) != len(candidate["configurations"]):
        raise ValueError("The retrieval candidate must include distinct configurations.")
    lexical_only = all(row["configuration"]["embedding_model"] in LEXICAL_MODELS for row in candidate_rows.values())
    expected_configs = {
        key for key, row in baseline_rows.items()
        if not lexical_only or row["configuration"]["embedding_model"] in LEXICAL_MODELS
    }
    if candidate_rows.keys() != expected_configs:
        raise ValueError("The retrieval candidate and baseline have different comparable configuration grids.")

    issues = []
    for key, row in candidate_rows.items():
        config = row["configuration"]
        prior = baseline_rows[key]
        if prior["index_fingerprint"] != row["index_fingerprint"] or prior["embedding"] != row["embedding"]:
            raise ValueError(f"Retrieval index identity changed for configuration {config}.")
        _record_decreases(issues, prior, row, CONFIG_METRICS, {"configuration": config})
        previous_cases = {item["case_id"]: item for item in prior["observations"]}
        current_cases = {item["case_id"]: item for item in row["observations"]}
        if previous_cases.keys() != current_cases.keys():
            raise ValueError(f"Retrieval cases changed for configuration {config}.")
        for case_id, before in previous_cases.items():
            after = current_cases[case_id]
            per_case = CASE_METRICS if before["expected_source_ids"] else ("abstained",)
            _record_decreases(issues, before, after, per_case, {"configuration": config, "case_id": case_id})

    return {
        "passed": not issues,
        "configurations_compared": len(candidate_rows),
        "baseline_configurations": len(baseline_rows),
        "regressions": issues,
    }


def _record_decreases(issues: list[dict], before: dict, after: dict, metrics: tuple[str, ...], identity: dict) -> None:
    for metric in metrics:
        expected = before[metric]
        actual = after[metric]
        if expected is not None and (actual is None or actual < expected):
            issues.append({**identity, "metric": metric, "baseline": expected, "candidate": actual})
