from copy import deepcopy

import pytest

from procureflow.evidence.regression import CONFIG_METRICS, compare_reports


def _fixture():
    lexical = {
        "configuration": {"embedding_model": "word-tfidf-v1", "chunking": "fixed"},
        "index_fingerprint": "same-corpus-model-and-config",
        "embedding": {"revision": "1"},
        "indexing_ms": 10.0,
        "median_latency_ms": 1.0,
        **dict.fromkeys(CONFIG_METRICS, 1.0),
        "observations": [{
            "case_id": "dev-a", "expected_source_ids": ["policy"], "recall": 1.0, "precision": 1.0,
            "reciprocal_rank": 1.0, "hit": 1, "ndcg": 1.0,
        }],
    }
    identity = {"schema_version": 2, "dataset_sha256": "dataset-hash", "split": "dev", "top_k": 5}
    neural = {**lexical, "configuration": {"embedding_model": "all-MiniLM-L6-v2", "chunking": "fixed"}}
    return {**identity, "configurations": [lexical, neural]}, {**identity, "configurations": [deepcopy(lexical)]}


def test_retrieval_gate_ignores_time_and_unrun_neural_configs_but_detects_rank_decline():
    baseline, candidate = _fixture()
    result = candidate["configurations"][0]
    result["indexing_ms"] = result["median_latency_ms"] = 999.0
    assert compare_reports(baseline, candidate)["passed"]

    result["mean_recall"] = 0.5
    result["observations"][0]["recall"] = 0.5
    comparison = compare_reports(baseline, candidate)
    assert not comparison["passed"]
    assert comparison["baseline_configurations"] == 2 and comparison["configurations_compared"] == 1
    assert {issue["metric"] for issue in comparison["regressions"]} == {"mean_recall", "recall"}


def test_retrieval_gate_requires_the_same_index_identity():
    baseline, candidate = _fixture()
    candidate["configurations"][0]["index_fingerprint"] = "different-corpus-model-or-config"
    with pytest.raises(ValueError, match="index identity changed"):
        compare_reports(baseline, candidate)


def test_retrieval_gate_rejects_a_missing_lexical_configuration():
    baseline, candidate = _fixture()
    missing = deepcopy(baseline["configurations"][0])
    missing["configuration"]["embedding_model"] = "char-trigram-tfidf-v1"
    baseline["configurations"].append(missing)
    with pytest.raises(ValueError, match="different comparable configuration grids"):
        compare_reports(baseline, candidate)
