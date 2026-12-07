"""Retrieve verbatim evidence from a synthetic corpus indexed in ChromaDB."""

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import chromadb
import numpy as np
from chromadb.config import Settings

DEFAULT_CORPUS = Path(__file__).resolve().parents[2] / "data" / "policies"
WORDS = re.compile(r"[a-z0-9]+")
EmbeddingModel = Literal["word-tfidf-v1", "char-trigram-tfidf-v1"]


@dataclass(frozen=True)
class IndexConfig:
    chunking: Literal["fixed", "recursive"] = "recursive"
    chunk_size: int = 420
    embedding_model: EmbeddingModel = "word-tfidf-v1"
    retrieval: Literal["similarity", "mmr"] = "similarity"

    def __post_init__(self) -> None:
        if (
            self.chunking not in {"fixed", "recursive"}
            or type(self.chunk_size) is not int
            or not 80 <= self.chunk_size <= 640
        ):
            raise ValueError("Use fixed or recursive chunking with a chunk size from 80 to 640 characters.")
        if self.embedding_model not in {"word-tfidf-v1", "char-trigram-tfidf-v1"}:
            raise ValueError("Unknown embedding model.")
        if self.retrieval not in {"similarity", "mmr"}:
            raise ValueError("Use similarity or mmr retrieval.")


@dataclass(frozen=True)
class _Chunk:
    source_id: str
    source_revision: str
    index: int
    text: str

    @property
    def citation_id(self) -> str:
        return f"{self.source_id}#{self.index:03d}"


def chunk_text(text: str, config: IndexConfig) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + config.chunk_size, len(text))
        if config.chunking == "recursive" and end < len(text):
            # Prefer paragraph, line, then word boundaries before splitting a long token.
            earliest = start + config.chunk_size // 3
            for separator in ("\n\n", "\n", " "):
                boundary = text.rfind(separator, earliest, end)
                if boundary != -1:
                    end = boundary + len(separator)
                    break
        content = text[start:end].strip()
        if content:
            chunks.append(content)
        start = end
    return chunks


class _Tfidf:
    def __init__(self, texts: list[str], model: EmbeddingModel) -> None:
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

    def encode(self, text: str) -> np.ndarray:
        vector = np.zeros(len(self._vocabulary), dtype=np.float32)
        for term, count in Counter(self._terms(text)).items():
            feature = self._vocabulary.get(term)
            if feature:
                index, idf = feature
                vector[index] = (1 + math.log(count)) * idf
        length = np.linalg.norm(vector)
        if length:
            vector /= length
        return vector


class PolicyIndex:
    """An offline Chroma collection with one immutable corpus and embedding vocabulary."""

    def __init__(
        self,
        corpus_dir: Path | str = DEFAULT_CORPUS,
        *,
        config: IndexConfig | None = None,
        persist_dir: Path | str | None = None,
    ) -> None:
        self.config = config or IndexConfig()
        chunks = []
        sources = {}
        for source in sorted(Path(corpus_dir).glob("*.md")):
            document = source.read_text(encoding="utf-8").strip()
            if not document:
                continue
            revision = hashlib.sha256(document.encode("utf-8")).hexdigest()
            sources[source.stem] = revision
            chunks.extend(
                _Chunk(source.stem, revision, index, text)
                for index, text in enumerate(chunk_text(document, self.config), start=1)
            )
        if not chunks:
            raise ValueError("The policy directory contains no nonempty Markdown documents.")

        manifest = {
            "sources": sources,
            "chunking": self.config.chunking,
            "chunk_size": self.config.chunk_size,
            "embedding_model": self.config.embedding_model,
        }
        self.fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        settings = Settings(anonymized_telemetry=False)
        self._client = (
            chromadb.EphemeralClient(settings=settings)
            if persist_dir is None
            else chromadb.PersistentClient(path=str(persist_dir), settings=settings)
        )
        self._collection = self._client.get_or_create_collection(
            name=f"policy-{self.fingerprint[:32]}",
            configuration={"hnsw": {"space": "cosine"}},
            metadata={"fingerprint": self.fingerprint, "embedding_model": self.config.embedding_model},
            embedding_function=None,
        )
        if self._collection.metadata != {
            "fingerprint": self.fingerprint,
            "embedding_model": self.config.embedding_model,
        }:
            raise ValueError("The stored Chroma collection does not match the policy index manifest.")
        documents = [chunk.text for chunk in chunks]
        self._embedding = _Tfidf(documents, self.config.embedding_model)
        if self._collection.count() == len(chunks):
            return
        batch_size = self._client.get_max_batch_size()
        for offset in range(0, len(chunks), batch_size):
            batch = chunks[offset:offset + batch_size]
            self._collection.upsert(
                ids=[chunk.citation_id for chunk in batch],
                documents=[chunk.text for chunk in batch],
                embeddings=[self._embedding.encode(chunk.text).tolist() for chunk in batch],
                metadatas=[{
                    "source_id": chunk.source_id,
                    "source_revision": chunk.source_revision,
                    "chunk_index": chunk.index,
                    "embedding_model": self.config.embedding_model,
                } for chunk in batch],
            )

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Enter a nonempty policy query.")
        if type(top_k) is not int or not 1 <= top_k <= 50:
            raise ValueError("top_k must be an integer from 1 to 50.")
        vector = self._embedding.encode(query)
        if not np.any(vector):
            return []

        # The small corpus supports exhaustive cosine ranking with stable citation-ID ties.
        result = self._collection.get(
            where={"embedding_model": self.config.embedding_model},
            include=["documents", "metadatas", "embeddings"],
        )
        if not result["ids"]:
            raise ValueError("The Chroma collection has no chunks for its configured model.")
        embeddings = np.asarray(result["embeddings"], dtype=np.float32)
        similarities = embeddings @ vector
        ranked = sorted(
            (index for index, similarity in enumerate(similarities) if similarity > 1e-6),
            key=lambda index: (-float(similarities[index]), result["ids"][index]),
        )
        if self.config.retrieval == "mmr":
            ranked = _mmr_order(similarities, embeddings, ranked[:top_k * 4], top_k)

        return [{
            "citation_id": result["ids"][index],
            "quote": result["documents"][index],
            "similarity": round(float(similarities[index]), 6),
            **result["metadatas"][index],
        } for index in ranked[:top_k]]

    def manifest(self) -> dict:
        return {
            "index_fingerprint": self.fingerprint,
            "configuration": asdict(self.config),
            "indexed_chunks": self._collection.count(),
        }

    def close(self) -> None:
        self._client.close()


def _mmr_order(similarities: np.ndarray, embeddings: np.ndarray, candidates: list[int], top_k: int) -> list[int]:
    selected: list[int] = []
    remaining = candidates.copy()
    while remaining and len(selected) < top_k:
        def score(index: int) -> float:
            relevance = float(similarities[index])
            redundancy = max((float(embeddings[prior] @ embeddings[index]) for prior in selected), default=0.0)
            return 0.7 * relevance - 0.3 * redundancy

        best = max(remaining, key=score)
        selected.append(best)
        remaining.remove(best)
    return selected
