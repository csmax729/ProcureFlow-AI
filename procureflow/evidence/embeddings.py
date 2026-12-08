"""Lexical and pinned CPU Sentence Transformers embedding providers."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import numpy as np

WORDS = re.compile(r"[a-z0-9]+")
LEXICAL_MODELS = ("word-tfidf-v1", "char-trigram-tfidf-v1")
NEURAL_MODELS = ("all-MiniLM-L6-v2", "bge-small-en-v1.5")
EMBEDDING_MODELS = LEXICAL_MODELS + NEURAL_MODELS


@dataclass(frozen=True)
class EmbeddingSpec:
    provider: str
    model_id: str
    revision: str
    query_prefix: str = ""


MODEL_SPECS = {
    "word-tfidf-v1": EmbeddingSpec("tfidf", "word-tfidf-v1", "1"),
    "char-trigram-tfidf-v1": EmbeddingSpec("tfidf", "char-trigram-tfidf-v1", "1"),
    "all-MiniLM-L6-v2": EmbeddingSpec(
        "sentence-transformers", "sentence-transformers/all-MiniLM-L6-v2",
        "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    ),
    "bge-small-en-v1.5": EmbeddingSpec(
        "sentence-transformers", "BAAI/bge-small-en-v1.5", "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        "Represent this sentence for searching relevant passages: ",
    ),
}


class EmbeddingProvider(Protocol):
    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, query: str) -> np.ndarray: ...


def build_embedding(
    model_name: str, documents: list[str], *, local_files_only: bool = False,
) -> EmbeddingProvider:
    if model_name in LEXICAL_MODELS:
        return TfidfEmbedding(documents, model_name)
    return SentenceEmbedding(MODEL_SPECS[model_name], local_files_only=local_files_only)


class TfidfEmbedding:
    def __init__(self, texts: list[str], model: str) -> None:
        self.model = model
        frequency: Counter[str] = Counter()
        for text in texts:
            frequency.update(set(self._terms(text)))
        self._vocabulary = {
            term: (index, math.log((1 + len(texts)) / (1 + frequency[term])) + 1)
            for index, term in enumerate(sorted(frequency))
        }
        if not self._vocabulary:
            raise ValueError("The corpus has no terms for the selected embedding model.")

    def _terms(self, text: str) -> list[str]:
        words = WORDS.findall(text.casefold())
        if self.model == "word-tfidf-v1":
            return words
        padded = " " + " ".join(words) + " "
        return [padded[index:index + 3] for index in range(len(padded) - 2)]

    def embed_query(self, query: str) -> np.ndarray:
        vector = np.zeros(len(self._vocabulary), dtype=np.float32)
        for term, count in Counter(self._terms(query)).items():
            feature = self._vocabulary.get(term)
            if feature:
                index, idf = feature
                vector[index] = (1 + math.log(count)) * idf
        length = np.linalg.norm(vector)
        if length:
            vector /= length
        return vector

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return np.stack([self.embed_query(text) for text in texts])


@lru_cache(maxsize=4)
def _load_model(model_id: str, revision: str, local_files_only: bool):
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as error:
        raise ValueError("Install the locked semantic extra with uv sync --locked --extra semantic.") from error
    try:
        return SentenceTransformer(
            model_id, revision=revision, device="cpu", trust_remote_code=False, token=False,
            local_files_only=local_files_only, model_kwargs={"use_safetensors": True},
        )
    except (OSError, RuntimeError) as error:
        raise ValueError(f"Could not load pinned CPU model {model_id}@{revision}: {error}") from error


class SentenceEmbedding:
    batch_size = 16

    def __init__(self, spec: EmbeddingSpec, *, local_files_only: bool) -> None:
        self._model = _load_model(spec.model_id, spec.revision, local_files_only)
        self._query_prefix = spec.query_prefix

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._encode(texts)

    def embed_query(self, query: str) -> np.ndarray:
        return self._encode([self._query_prefix + query])[0]

    def _encode(self, texts: list[str]) -> np.ndarray:
        vectors = np.asarray(self._model.encode(
            texts, batch_size=self.batch_size, normalize_embeddings=True,
            convert_to_numpy=True, show_progress_bar=False, prompt="",
        ), dtype=np.float32)
        if vectors.shape != (len(texts), 384) or not np.all(np.isfinite(vectors)):
            raise ValueError("The pinned embedding model did not return finite 384-dimensional vectors.")
        return vectors
