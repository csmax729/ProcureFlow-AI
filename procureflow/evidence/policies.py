"""Retrieve verbatim evidence from a synthetic corpus indexed in ChromaDB."""

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import chromadb
import numpy as np
from chromadb.config import Settings

from .embeddings import MODEL_SPECS, build_embedding

DEFAULT_CORPUS = Path(__file__).resolve().parents[2] / "data" / "policies"
INDEX_FORMAT = 2


@dataclass(frozen=True)
class IndexConfig:
    chunking: Literal["fixed", "recursive"] = "recursive"
    chunk_size: int = 420
    embedding_model: str = "word-tfidf-v1"
    retrieval: Literal["similarity", "mmr"] = "similarity"

    def __post_init__(self) -> None:
        if (
            self.chunking not in {"fixed", "recursive"}
            or type(self.chunk_size) is not int
            or not 80 <= self.chunk_size <= 640
        ):
            raise ValueError("Use fixed or recursive chunking with a chunk size from 80 to 640 characters.")
        if self.embedding_model not in MODEL_SPECS:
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


class PolicyIndex:
    """An immutable Chroma collection for a corpus, chunking, and embedding model."""

    def __init__(
        self,
        corpus_dir: Path | str = DEFAULT_CORPUS,
        *,
        config: IndexConfig | None = None,
        persist_dir: Path | str | None = None,
        local_files_only: bool = False,
    ) -> None:
        start = time.perf_counter()
        self.config = config or IndexConfig()
        self._model = MODEL_SPECS[self.config.embedding_model]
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
            "index_format": INDEX_FORMAT,
            "sources": sources,
            "chunking": self.config.chunking,
            "chunk_size": self.config.chunk_size,
            "embedding": asdict(self._model),
        }
        self.fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        documents = [chunk.text for chunk in chunks]
        self._embedding = build_embedding(self.config.embedding_model, documents, local_files_only=local_files_only)
        settings = Settings(anonymized_telemetry=False)
        self._client = (
            chromadb.EphemeralClient(settings=settings)
            if persist_dir is None
            else chromadb.PersistentClient(path=str(persist_dir), settings=settings)
        )
        metadata = {
            "fingerprint": self.fingerprint,
            "embedding_model": self.config.embedding_model,
            "model_revision": self._model.revision,
        }
        try:
            self._collection = self._client.get_or_create_collection(
                name=f"policy-{self.fingerprint[:32]}",
                configuration={"hnsw": {"space": "cosine"}},
                metadata=metadata,
                embedding_function=None,
            )
            if self._collection.metadata != metadata:
                raise ValueError("The stored Chroma collection does not match the policy index manifest.")
            self.cache_hit = self._collection.count() == len(chunks)
            if not self.cache_hit:
                self._index_chunks(chunks)
        except Exception:
            self._client.close()
            raise
        self.indexing_ms = (time.perf_counter() - start) * 1000

    def _index_chunks(self, chunks: list[_Chunk]) -> None:
        batch_size = self._client.get_max_batch_size()
        for offset in range(0, len(chunks), batch_size):
            batch = chunks[offset:offset + batch_size]
            documents = [chunk.text for chunk in batch]
            self._collection.upsert(
                ids=[chunk.citation_id for chunk in batch],
                documents=documents,
                embeddings=self._embedding.embed_documents(documents).tolist(),
                metadatas=[{
                    "source_id": chunk.source_id,
                    "source_revision": chunk.source_revision,
                    "chunk_index": chunk.index,
                    "embedding_model": self.config.embedding_model,
                } for chunk in batch],
            )

    def search(
        self, query: str, top_k: int = 5, *, retrieval: Literal["similarity", "mmr"] | None = None,
    ) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Enter a nonempty policy query.")
        if type(top_k) is not int or not 1 <= top_k <= 50:
            raise ValueError("top_k must be an integer from 1 to 50.")
        if retrieval is None:
            retrieval = self.config.retrieval
        if retrieval not in {"similarity", "mmr"}:
            raise ValueError("Use similarity or mmr retrieval.")
        vector = self._embedding.embed_query(query)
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
        if retrieval == "mmr":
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
            "embedding": asdict(self._model),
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
