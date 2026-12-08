import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from langgraph.errors import GraphInterrupt
from langsmith import Client

from procureflow.observability import Telemetry, publish_report


def test_metadata_only_trace_preserves_parent_and_masks_errors():
    client = Mock(spec=Client)
    telemetry = Telemetry(client, correlation_key=b"stable-test-key")
    with telemetry.workflow("private-request-id", "start") as root:
        with telemetry.span("supplier_lookup", "tool") as tool:
            tool["token"] = "secret-tool-token"
        with pytest.raises(RuntimeError, match="private vendor"):
            with telemetry.span("extract_request", "llm"):
                raise RuntimeError("private vendor")
        with pytest.raises(GraphInterrupt):
            with telemetry.span("await_approval"):
                raise GraphInterrupt(())
        root.update(status="pending_approval", explanation_source="fallback", reason="private reason")
    assert client.create_run.call_count == client.update_run.call_count == 4
    updates = [call.kwargs for call in client.update_run.call_args_list]
    starts = [call.kwargs for call in client.create_run.call_args_list]
    traces = json.dumps([starts, updates], default=str)
    for secret in ("private-request-id", "private vendor", "private reason", "secret-tool-token"):
        assert secret not in traces
    assert telemetry.request_reference("private-request-id") in traces
    assert any(update.get("error") == "stage_failed" for update in updates)
    assert any(update.get("outputs", {}).get("outcome") == "paused" for update in updates)
    assert starts[1]["parent_run_id"] == starts[0]["id"]


def test_tracing_disabled_without_explicit_key(monkeypatch):
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    recorder = Telemetry.configured(True)
    with recorder.workflow("test-request", "start") as outcome:
        outcome["status"] = "rejected"


def test_benchmark_publication_uses_comparable_sanitized_dataset():
    dataset = SimpleNamespace(id=uuid4())
    client = Mock(spec=Client)
    client.has_dataset.side_effect = [False, True]
    client.create_dataset.return_value = dataset
    client.read_dataset.return_value = dataset
    report = {
        "dataset_sha256": "a" * 64,
        "provider": "llamacpp",
        "revision": "b" * 40,
        "model": "redacted model detail",
        "prompt_version": "private prompt version",
        "results": [{"id": "private case ID", "passed": True, "routing_correct": True, "message": "private prompt"}],
    }
    publish_report(client, report)
    publish_report(client, {**report, "model": "secondary redacted model"})
    client.create_dataset.assert_called_once()
    client.create_examples.assert_called_once()
    client.read_dataset.assert_called_once()
    assert client.evaluate.call_count == 2
    payload = client.create_examples.call_args.kwargs
    replay, evaluation = client.evaluate.call_args.args[0], client.evaluate.call_args.kwargs
    output = replay(payload["inputs"][0])
    assert output == {"passed": True, "routing_correct": True}
    assert evaluation["evaluators"][0](output, payload["outputs"][0])["score"] == 1
    assert evaluation["data"] == dataset.id
    calls = str(client.mock_calls)
    assert "private" not in calls and "redacted" not in calls
