"""Opt-in metadata-only LangSmith tracing and publication of benchmark scores."""

import argparse
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from langgraph.errors import GraphInterrupt
from langsmith import Client
from langsmith.run_trees import RunTree


LOGGER = logging.getLogger(__name__)
OUTCOMES = {
    "status": {"blocked", "processing", "pending_approval", "ordered", "rejected", "escalated", "needs_clarification"},
    "failure_category": {"agent", "tool", "data", "retrieval", "llm"},
    "explanation_source": {"model", "fallback"},
}
PROVIDERS = {"scripted", "llamacpp", "ollama", "openai"}
CASE_SCORES = (
    "passed", "routing_correct", "tool_selection_correct", "citation_grounded", "policy_enforcement_correct",
    "tool_arguments_correct", "explanation_complete", "evidence_sufficient", "fallback_correct",
)


class Telemetry:
    """Record operational events using only IDs and application-defined categories."""

    def __init__(self, client: Client | None = None, correlation_key: bytes | None = None) -> None:
        self._client = client
        self._key = correlation_key if correlation_key is not None else secrets.token_bytes(32)
        self._parent: ContextVar[RunTree | None] = ContextVar("procureflow_trace_parent", default=None)

    @classmethod
    def configured(cls, enabled: bool) -> "Telemetry":
        api_key = os.getenv("LANGSMITH_API_KEY")
        if not enabled or not api_key:
            return cls()
        key = os.getenv("PROCUREFLOW_TRACE_CORRELATION_KEY")
        return cls(Client(api_key=api_key), key.encode() if key else None)

    def request_reference(self, request_id: str) -> str:
        return hmac.digest(self._key, request_id.encode("utf-8"), "sha256").hex()

    def workflow(self, request_id: str, operation: str):
        metadata = {"request_ref": self.request_reference(request_id), "operation": operation}
        return self.span("procureflow.workflow", "chain", root_metadata=metadata)

    @contextmanager
    def span(self, name: str, kind: str = "chain", *, root_metadata: dict | None = None) -> Iterator[dict]:
        outcome: dict = {}
        parent = self._parent.get()
        if self._client is None or (parent is None and root_metadata is None):
            yield outcome
            return
        try:
            run = (
                parent.create_child(name, run_type=kind, inputs={})
                if parent is not None else
                RunTree(name=name, run_type=kind, inputs={}, extra={"metadata": root_metadata}, ls_client=self._client)
            )
            run.post()
        except Exception:  # noqa: BLE001
            LOGGER.warning("ProcureFlow trace could not be started")
            yield outcome
            return
        token = self._parent.set(run)
        terminal = "completed"
        try:
            yield outcome
        except GraphInterrupt:
            terminal = "paused"
            raise
        except BaseException:
            terminal = "error"
            raise
        finally:
            self._parent.reset(token)
            safe = {key: value for key, value in outcome.items() if isinstance(value, str) and value in OUTCOMES.get(key, ())}
            try:
                run.end(outputs={"outcome": terminal, **safe}, error="stage_failed" if terminal == "error" else None)
                run.patch()
            except Exception:  # noqa: BLE001
                LOGGER.warning("ProcureFlow trace could not be completed")

    def flush(self) -> None:
        if self._client is not None:
            try:
                self._client.flush()
            except Exception:  # noqa: BLE001
                LOGGER.warning("ProcureFlow trace queue could not be flushed")


def publish_report(client: Client, report: dict) -> Any:
    """Replay sanitized local scores as a comparable LangSmith experiment."""
    digest = report.get("dataset_sha256", "")
    if not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None:
        raise ValueError("The report needs a valid dataset SHA-256 fingerprint.")
    scores = {}
    for row in report.get("results", []):
        key = hashlib.sha256(row["id"].encode()).hexdigest()
        if key in scores:
            raise ValueError("The report contains duplicate cases.")
        scores[key] = {name: row[name] for name in CASE_SCORES if isinstance(row.get(name), bool)}
    if not scores:
        raise ValueError("The report contains no scored cases.")
    population = hashlib.sha256("\n".join(sorted(scores)).encode()).hexdigest()
    name = f"procureflow-{digest[:12]}-{population[:12]}"
    if client.has_dataset(dataset_name=name):
        dataset = client.read_dataset(dataset_name=name)
    else:
        dataset = client.create_dataset(name, description="Synthetic procurement case fingerprints and pass labels")
        client.create_examples(
            dataset_id=dataset.id,
            inputs=[{"case_ref": key} for key in sorted(scores)],
            outputs=[{"passed": True} for _ in scores],
        )

    def replay(inputs: dict) -> dict:
        return scores[inputs["case_ref"]]

    def workflow_pass(outputs: dict, reference_outputs: dict) -> dict:
        return {"key": "workflow_pass", "score": int(outputs.get("passed") == reference_outputs["passed"])}

    provider = report.get("provider")
    revision = str(report.get("revision", ""))
    if not re.fullmatch(r"[a-f0-9]{7,64}", revision):
        revision = "working-tree"
    manifest = {
        "dataset_sha256": digest,
        "population_sha256": population,
        "provider": provider if provider in PROVIDERS else "unknown",
        "model_fingerprint": hashlib.sha256(str(report.get("model", "")).encode()).hexdigest(),
        "prompt_fingerprint": hashlib.sha256(str(report.get("prompt_version", "")).encode()).hexdigest(),
        "revision": revision,
    }
    return client.evaluate(replay, data=dataset.id, evaluators=[workflow_pass], experiment_prefix="procureflow", metadata=manifest)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    publish = commands.add_parser("publish", help="publish allowlisted scores from a locally generated benchmark JSON report")
    publish.add_argument("report", type=Path)
    reference = commands.add_parser("request-ref", help="derive a hosted trace reference from a local request ID")
    reference.add_argument("request_id")
    args = parser.parse_args()
    if args.action == "request-ref":
        key = os.getenv("PROCUREFLOW_TRACE_CORRELATION_KEY")
        if not key:
            parser.error("Set the same PROCUREFLOW_TRACE_CORRELATION_KEY as the API service.")
        print(Telemetry(correlation_key=key.encode()).request_reference(args.request_id))
        return 0
    if not os.getenv("LANGSMITH_API_KEY"):
        parser.error("Set LANGSMITH_API_KEY to publish. Local benchmark reports remain available independently.")
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        publish_report(Client(), report)
    except Exception:  # noqa: BLE001
        parser.exit(1, "LangSmith publication failed. Check report shape, service configuration, and permissions.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
