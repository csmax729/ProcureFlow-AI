"""Compare policy retrieval with labeled source-level relevance."""

import itertools
import json
import platform
import statistics
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import chromadb
import numpy as np

from .policies import DEFAULT_CORPUS, IndexConfig, PolicyIndex


def compare_retrieval(
    *,
    split: str = "dev",
    top_k: int = 5,
    corpus_dir: Path | str = DEFAULT_CORPUS,
    dataset_path: Path | str | None = None,
) -> dict:
    if split not in {"dev", "held-out"}:
        raise ValueError("Choose dev or held-out.")
    if dataset_path is None:
        dataset_path = Path(corpus_dir) / "retrieval-cases.json"
    dataset = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    cases = [case for case in dataset["cases"] if case["split"] == split]
    if not cases:
        raise ValueError(f"No retrieval cases found for {split}.")

    grid = itertools.product(
        ("fixed", "recursive"),
        (256, 512),
        ("word-tfidf-v1", "char-trigram-tfidf-v1"),
        ("similarity", "mmr"),
    )
    rows = []
    with TemporaryDirectory(prefix="procureflow-retrieval-") as storage:
        for chunking, chunk_size, embedding_model, retrieval in grid:
            config = IndexConfig(chunking, chunk_size, embedding_model, retrieval)
            with closing(PolicyIndex(corpus_dir, config=config, persist_dir=storage)) as index:
                manifest = index.manifest()
                observations = [_measure(index, case, top_k) for case in cases]
            rows.append({
                **manifest,
                "mean_recall": round(statistics.mean(row["recall"] for row in observations), 4),
                "mrr": round(statistics.mean(row["reciprocal_rank"] for row in observations), 4),
                "median_latency_ms": round(statistics.median(row["latency_ms"] for row in observations), 3),
                "observations": observations,
            })

    return {
        "dataset_version": dataset["version"],
        "split": split,
        "top_k": top_k,
        "case_count": len(cases),
        "method": "Rank Chroma-stored vectors by cosine or cosine with MMR, score source IDs at cutoff, and macro-average over requests",
        "run_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": {
            "platform": platform.system(),
            "python": platform.python_version(),
            "chromadb": chromadb.__version__,
            "numpy": np.__version__,
        },
        "configurations": rows,
    }


def _measure(index: PolicyIndex, case: dict, top_k: int) -> dict:
    expected = set(case["source_ids"])
    if not expected:
        raise ValueError(f"Missing source labels for {case['id']}.")
    start = time.perf_counter()
    results = index.search(case["query"], top_k=top_k)
    latency_ms = (time.perf_counter() - start) * 1000
    retrieved = [row["source_id"] for row in results]
    first_relevant = next((rank for rank, source in enumerate(retrieved, start=1) if source in expected), None)
    return {
        "case_id": case["id"],
        "expected_source_ids": sorted(expected),
        "retrieved_source_ids": retrieved,
        "recall": len(expected.intersection(retrieved)) / len(expected),
        "reciprocal_rank": 1 / first_relevant if first_relevant is not None else 0,
        "latency_ms": round(latency_ms, 3),
    }
