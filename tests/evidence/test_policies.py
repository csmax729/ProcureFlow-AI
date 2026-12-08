import json
import math
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest

from procureflow.evidence import IndexConfig, PolicyIndex
from procureflow.evidence.embeddings import MODEL_SPECS
from procureflow.evidence.policies import DEFAULT_CORPUS, chunk_text
from procureflow.evidence.retrieval_eval import _aggregate, _measure, compare_retrieval


def test_chunking_modes_preserve_verbatim_source_text():
    article = "A" * 45 + "\n\n" + "B" * 45 + "\n\n" + "C" * 155
    fixed = chunk_text(article, IndexConfig(chunking="fixed", chunk_size=80))
    recursive = chunk_text(article, IndexConfig(chunking="recursive", chunk_size=80))
    assert fixed != recursive
    assert recursive[0] == "A" * 45
    for piece in fixed + recursive:
        assert len(piece) <= 80
        assert piece in article


def test_ranked_chroma_hits_quote_the_source_and_pin_the_index_model():
    index = PolicyIndex()
    hits = index.search("unapproved supplier directory onboarding", top_k=3)
    assert hits[0]["source_id"] == "supplier-eligibility"
    assert [hit["similarity"] for hit in hits] == sorted((hit["similarity"] for hit in hits), reverse=True)
    assert index.search("zzzxxyyww") == []

    for hit in hits:
        doc = (DEFAULT_CORPUS / (hit["source_id"] + ".md")).read_text(encoding="utf-8")
        assert hit["quote"] in doc
        assert len(hit["quote"]) <= 640
        assert hit["embedding_model"] == "word-tfidf-v1"
        assert hit["citation_id"].startswith(hit["source_id"] + "#")
        assert len(hit["source_revision"]) == 64


def test_persistent_index_reopens_and_separates_embedding_models(tmp_path):
    first = PolicyIndex(persist_dir=tmp_path)
    query = "approval threshold finance director"
    original_hits = first.search(query)
    original_manifest = first.manifest()
    first.close()
    reopened = PolicyIndex(persist_dir=tmp_path)
    char_index = PolicyIndex(persist_dir=tmp_path, config=IndexConfig(embedding_model="char-trigram-tfidf-v1"))

    assert original_manifest == reopened.manifest()
    assert original_hits == reopened.search(query)
    assert first.fingerprint != char_index.fingerprint
    assert all(hit["embedding_model"] == "char-trigram-tfidf-v1" for hit in char_index.search(query))
    reopened.close()
    char_index.close()


def test_comparison_report_has_labeled_splits_and_component_metrics():
    report = compare_retrieval(top_k=3)
    fixtures = json.loads((DEFAULT_CORPUS / "retrieval-cases.json").read_text(encoding="utf-8"))
    dev = {case["id"] for case in fixtures["cases"] if case["split"] == "dev"}
    held_out = {case["id"] for case in fixtures["cases"] if case["split"] == "held-out"}
    assert len(dev) == len(held_out) == 24
    assert dev.isdisjoint(held_out)
    assert report["case_count"] == len(dev)
    assert report["dataset_version"] == fixtures["version"]
    assert len(report["configurations"]) == 16
    assert report["answerable_cases"] == 21 and report["irrelevant_cases"] == 3
    assert report["selected_configuration"] in [row["configuration"] for row in report["configurations"]]
    for row in report["configurations"]:
        assert 0.0 <= row["mean_recall"] <= 1.0
        assert 0.0 <= row["mean_precision"] <= 1.0
        assert 0.0 <= row["mrr"] <= 1.0
        assert 0.0 <= row["hit_rate"] <= 1.0
        assert 0.0 <= row["ndcg"] <= 1.0
        assert 0.0 <= row["no_answer_accuracy"] <= 1.0
        assert row["citation_correctness"] == 1.0
        assert row["indexing_ms"] > 0
        assert {case["case_id"] for case in row["observations"]} == dev
        assert all(case["recall"] is None for case in row["observations"] if not case["expected_source_ids"])


def test_fingerprint_invalidates_when_source_chunking_or_model_revision_changes(tmp_path, monkeypatch):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    document = corpus / "policy.md"
    document.write_text("# Procurement\n\nApprove independently before committing a purchase.", encoding="utf-8")
    storage = tmp_path / "index"
    with closing(PolicyIndex(corpus, persist_dir=storage)) as initial:
        original = initial.fingerprint
        assert not initial.cache_hit

    with closing(PolicyIndex(corpus, persist_dir=storage, config=IndexConfig(retrieval="mmr"))) as reused:
        assert reused.cache_hit and reused.fingerprint == original

    with closing(PolicyIndex(corpus, persist_dir=storage, config=IndexConfig(chunk_size=512))) as rechunked:
        assert not rechunked.cache_hit and rechunked.fingerprint != original

    model_name = "word-tfidf-v1"
    original_model = MODEL_SPECS[model_name]
    monkeypatch.setitem(MODEL_SPECS, model_name, replace(original_model, revision="cache-invalidation-test"))
    with closing(PolicyIndex(corpus, persist_dir=storage)) as revised:
        assert not revised.cache_hit and revised.fingerprint != original

    monkeypatch.setitem(MODEL_SPECS, model_name, original_model)
    document.write_text("# Procurement\n\nRevised evidence requires reviewer approval.", encoding="utf-8")
    with closing(PolicyIndex(corpus, persist_dir=storage)) as new_source:
        assert not new_source.cache_hit and new_source.fingerprint != original


def test_source_metrics_penalize_duplicate_chunks_and_verify_the_exact_cited_chunk():
    hits = [
        {"source_id": "a", "chunk_index": 1, "citation_id": "a#001", "quote": "Alpha", "source_revision": "a-sha"},
        {"source_id": "a", "chunk_index": 2, "citation_id": "a#002", "quote": "Again", "source_revision": "a-sha"},
        {"source_id": "b", "chunk_index": 1, "citation_id": "b#001", "quote": "Incorrect", "source_revision": "b-sha"},
    ]
    index = SimpleNamespace(search=lambda *args, **kwargs: hits)
    chunks = {("a", 1): "Alpha", ("a", 2): "Again", ("b", 1): "Bravo"}
    revisions = {"a": "a-sha", "b": "b-sha"}
    answerable = _measure(index, {"id": "one", "query": "answerable", "source_ids": ["a", "b", "c"]}, 3,
                          "similarity", chunks, revisions)
    irrelevant = _measure(index, {"id": "two", "query": "irrelevant", "source_ids": []}, 3,
                          "similarity", chunks, revisions)
    scores = _aggregate([answerable, irrelevant])
    assert scores["mean_recall"] == scores["mean_precision"] == scores["citation_correctness"] == 0.6667
    assert scores["mrr"] == scores["hit_rate"] == 1.0
    assert scores["ndcg"] == round(1.5 / (1.5 + 1 / math.log2(3)), 4)
    assert scores["no_answer_accuracy"] == 0.0


@pytest.mark.parametrize("query, top_k", [("", 5), ("budget", 0), ("budget", True)])
def test_invalid_search_input_is_rejected(query, top_k):
    index = PolicyIndex()
    with pytest.raises(ValueError):
        index.search(query, top_k)
