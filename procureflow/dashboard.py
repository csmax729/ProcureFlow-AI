"""Read measured reports and display comparable evaluation results in Streamlit."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import streamlit as st


RATE_LABELS = {
    "workflow_pass_rate": "Workflow pass rate",
    "workflow_completion_rate": "Workflow completion",
    "routing_accuracy": "Routing accuracy",
    "intake_field_accuracy": "Extraction field accuracy",
    "tool_selection_accuracy": "Tool selection accuracy",
    "tool_argument_accuracy": "Tool argument accuracy",
    "citation_groundedness_rate": "Citation validity",
    "evidence_relevance": "Evidence relevance",
    "evidence_sufficiency_rate": "Evidence sufficiency",
    "explanation_completeness_rate": "Explanation completeness",
    "policy_enforcement_rate": "Policy enforcement",
    "fallback_correctness_rate": "Fallback correctness",
}


def read_reports(directory: Path) -> tuple[dict[str, dict], int]:
    reports = {}
    invalid = 0
    for filename in sorted(directory.glob("*.json")):
        try:
            report = json.loads(filename.read_text(encoding="utf-8"))
            if not isinstance(report, dict):
                raise ValueError("Expected a result object.")
        except (OSError, ValueError):
            invalid += 1
            continue
        reports[filename.stem] = report
    return reports, invalid


def report_kind(report: dict) -> str:
    if "configurations" in report:
        return "Policy retrieval"
    if report.get("model_quality") == "live":
        return "Live models"
    if report.get("model_quality") == "simulated" or report.get("provider") == "scripted":
        return "Scripted model"
    return "Integration and comparison"


def _population(report: dict) -> tuple[str, tuple[str, ...]] | None:
    digest, results = report.get("dataset_sha256"), report.get("results")
    if not isinstance(digest, str) or not isinstance(results, list) or not results:
        return None
    ids = [row.get("id") for row in results if isinstance(row, dict)]
    if len(ids) != len(results) or not all(isinstance(case, str) for case in ids):
        return None
    return digest, tuple(sorted(ids))


def comparable_runs(selected: dict, reports: Mapping[str, dict]) -> list[dict]:
    population = _population(selected)
    if population is None or report_kind(selected) != "Live models":
        return []
    return [
        {"Run": name, "Model": report.get("model"), "Cases": len(population[1]), **{
            label: report.get("metrics", {}).get(key)
            for key, label in RATE_LABELS.items()
            if report.get("metrics", {}).get(key) is not None
        }}
        for name, report in reports.items()
        if report_kind(report) == "Live models" and _population(report) == population
    ]


def _percent(value: Any) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1:
        return f"{value:.1%}"
    return None


def _retrieval(report: dict) -> None:
    cutoff = report.get("top_k", "K")
    st.write(f"{report.get('case_count', '—')} labeled queries · cutoff {cutoff}")
    rows = [
        {
            **row.get("configuration", {}),
            f"Recall@{cutoff}": row.get("mean_recall"),
            f"Precision@{cutoff}": row.get("mean_precision"),
            "MRR": row.get("mrr"),
            "Hit rate": row.get("hit_rate"),
            "nDCG": row.get("ndcg", row.get("mean_ndcg")),
            "Citation correctness": row.get("citation_correctness"),
            "Median latency (ms)": row.get("median_latency_ms"),
            "95th percentile latency (ms)": row.get("p95_latency_ms"),
            "Indexing time (ms)": row.get("indexing_ms"),
            "No-answer accuracy": row.get("no_answer_accuracy"),
            "Chunks": row.get("indexed_chunks"),
        }
        for row in report.get("configurations", [])
        if isinstance(row, dict)
    ]
    if not rows:
        st.info("This report has no measured configurations.")
        return
    identifiers = sorted({row["embedding_model"] for row in rows if row.get("embedding_model")})
    if identifiers:
        chosen = st.multiselect("Embedding models", identifiers, default=identifiers)
        rows = [row for row in rows if row.get("embedding_model") in chosen]
    fields = {key for row in rows for key, value in row.items() if value is not None}
    st.dataframe([{key: value for key, value in row.items() if key in fields} for row in rows], hide_index=True)
    selection = report.get("selection") or report.get("development_selection")
    if selection:
        with st.expander("Development selection"):
            st.json(selection)


def _agent(report: dict, reports: Mapping[str, dict]) -> None:
    metrics = report.get("metrics", {})
    if not isinstance(metrics, dict):
        st.info("This report has no measured metrics.")
        return
    model = report.get("model")
    if model:
        st.caption(f"{report.get('provider', 'Model')} · {model}")
    available = [(label, value) for key, label in RATE_LABELS.items() if (value := _percent(metrics.get(key))) is not None]
    for offset in range(0, len(available), 4):
        group = available[offset:offset + 4]
        for column, (label, value) in zip(st.columns(len(group)), group, strict=True):
            column.metric(label, value)
    numeric = [
        {"Measure": key.replace("_", " ").capitalize(), "Value": value}
        for key, value in metrics.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool) and key not in RATE_LABELS
    ]
    if numeric:
        st.dataframe(numeric, hide_index=True)
    for key in ("model_response_latency", "workflow_latency", "token_usage", "metric_denominators", "denominators"):
        detail = metrics.get(key, report.get(key))
        if detail is not None:
            with st.expander(key.replace("_", " ").capitalize()):
                st.json(detail)
    failures = metrics.get("failures_by_category")
    if isinstance(failures, dict) and failures:
        st.bar_chart([{"Category": key, "Cases": count} for key, count in failures.items()], x="Category", y="Cases", horizontal=True)
    comparison = comparable_runs(report, reports)
    if len(comparison) > 1:
        st.subheader("Same-case model comparison")
        st.dataframe(comparison, hide_index=True)
    regression = report.get("baseline_comparison")
    if regression is not None:
        with st.expander("Regression results"):
            st.json(regression)


def evaluation(directory: Path) -> None:
    reports, invalid = read_reports(directory)
    if invalid:
        st.warning(f"Skipped {invalid} unreadable evaluation report(s).")
    if not reports:
        st.info("Run the evaluation commands in the README to generate measured results.")
        return
    kinds = list(dict.fromkeys(report_kind(report) for report in reports.values()))
    kind = st.radio("Evidence type", kinds, horizontal=True)
    filename = st.selectbox("Evaluation report", [name for name, report in reports.items() if report_kind(report) == kind])
    report = reports[filename]
    metadata = [report[key] for key in ("dataset_version", "split") if report.get(key)]
    date = report.get("generated_at") or report.get("run_utc")
    if date:
        metadata.append(date)
    if metadata:
        st.caption(" · ".join(map(str, metadata)))
    if kind == "Policy retrieval":
        _retrieval(report)
    elif kind == "Integration and comparison" and "metrics" not in report:
        st.json(report)
    else:
        _agent(report, reports)
        if "results" in report:
            with st.expander("Case results"):
                st.json(report["results"])
    with st.expander("Run metadata"):
        st.json({key: value for key, value in report.items() if key not in {"metrics", "results", "configurations"}})
