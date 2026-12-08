import json

from procureflow.dashboard import comparable_runs, read_reports, report_kind


def test_dashboard_keeps_different_case_populations_out_of_comparison():
    base = {
        "model_quality": "live", "model": "qwen-a", "dataset_sha256": "dataset",
        "results": [{"id": "two"}, {"id": "one"}], "metrics": {"routing_accuracy": 0.5},
    }
    samples = {
        "a": base,
        "b": {**base, "model": "qwen-b", "results": list(reversed(base["results"]))},
        "c": {**base, "results": [{"id": "one"}]},
        "offline": {**base, "model_quality": "simulated"},
    }
    comparison = comparable_runs(base, samples)
    assert [row["Run"] for row in comparison] == ["a", "b"]
    assert comparison[0]["Cases"] == 2
    assert report_kind(samples["offline"]) == "Scripted model"


def test_dashboard_ignores_invalid_json_and_handles_empty_directory(tmp_path):
    assert read_reports(tmp_path) == ({}, 0)
    (tmp_path / "bad.json").write_text("[", encoding="utf-8")
    (tmp_path / "retrieval.json").write_text(json.dumps({"configurations": []}), encoding="utf-8")
    reports, rejected = read_reports(tmp_path)
    assert rejected == 1
    assert report_kind(reports["retrieval"]) == "Policy retrieval"
