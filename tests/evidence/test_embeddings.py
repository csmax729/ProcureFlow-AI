import sys
from types import SimpleNamespace

import numpy as np
import pytest

from procureflow.evidence.embeddings import (
    MODEL_SPECS,
    NEURAL_MODELS,
    _load_model,
    build_embedding,
)


@pytest.mark.parametrize("model_name", NEURAL_MODELS)
def test_sentence_encoder_pins_cpu_model_and_normalizes_documents_and_queries(monkeypatch, model_name):
    loads = []
    batches = []

    class FakeSentenceTransformer:
        def __init__(self, model_id, **kwargs):
            loads.append((model_id, kwargs))

        def encode(self, texts, **kwargs):
            batches.append((texts, kwargs))
            return np.full((len(texts), 384), 1 / np.sqrt(384))

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=FakeSentenceTransformer))
    _load_model.cache_clear()
    try:
        provider = build_embedding(model_name, [], local_files_only=True)
        documents = provider.embed_documents(["First document", "Second document"])
        query = provider.embed_query("Which document?")
        build_embedding(model_name, [], local_files_only=True)
    finally:
        _load_model.cache_clear()

    spec = MODEL_SPECS[model_name]
    assert len(loads) == 1
    model_id, model_options = loads[0]
    assert model_id == spec.model_id
    assert model_options["device"] == "cpu"
    assert model_options["revision"] == spec.revision
    assert model_options["local_files_only"] and not model_options["trust_remote_code"]
    assert model_options["token"] is False and model_options["model_kwargs"] == {"use_safetensors": True}
    assert [texts for texts, _ in batches] == [
        ["First document", "Second document"], [spec.query_prefix + "Which document?"],
    ]
    assert all(options["normalize_embeddings"] and options["batch_size"] == 16 for _, options in batches)
    assert documents.shape == (2, 384) and query.shape == (384,)
    np.testing.assert_allclose(np.linalg.norm(documents, axis=1), [1, 1], rtol=1e-6)
