import json

import pytest

from procureflow.evidence import IndexConfig, PolicyIndex
from procureflow.evidence.policies import DEFAULT_CORPUS, chunk_text
from procureflow.evidence.retrieval_eval import compare_retrieval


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
    assert dev and held_out and dev.isdisjoint(held_out)
    assert report["case_count"] == len(dev)
    assert report["dataset_version"] == fixtures["version"]
    assert len(report["configurations"]) == 16
    for row in report["configurations"]:
        assert 0.0 <= row["mean_recall"] <= 1.0
        assert 0.0 <= row["mrr"] <= 1.0
        assert {case["case_id"] for case in row["observations"]} == dev


@pytest.mark.parametrize("query, top_k", [("", 5), ("budget", 0), ("budget", True)])
def test_invalid_search_input_is_rejected(query, top_k):
    index = PolicyIndex()
    with pytest.raises(ValueError):
        index.search(query, top_k)
