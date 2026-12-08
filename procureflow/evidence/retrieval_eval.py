"""Compare lexical and neural policy retrieval against human-authored source labels."""

import hashlib
import itertools
import json
import math
import platform
import statistics
import time
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import chromadb
import numpy as np

from .embeddings import EMBEDDING_MODELS, LEXICAL_MODELS, NEURAL_MODELS
from .policies import DEFAULT_CORPUS, IndexConfig, PolicyIndex, chunk_text

RETRIEVAL_MODES = ("similarity", "mmr")
RANKING_METRICS = ("recall", "precision", "reciprocal_rank", "hit", "ndcg")


def compare_retrieval(
    *,
    split: str = "dev",
    top_k: int = 5,
    corpus_dir: Path | str = DEFAULT_CORPUS,
    dataset_path: Path | str | None = None,
    embedding_models: tuple[str, ...] = LEXICAL_MODELS,
    local_files_only: bool = False,
    dev_report_path: Path | str | None = None,
    revision: str | None = None,
) -> dict:
    if split not in {"dev", "held-out"}:
        raise ValueError("Choose dev or held-out.")
    if type(top_k) is not int or not 1 <= top_k <= 50:
        raise ValueError("top_k must be an integer from 1 to 50.")
    if not embedding_models or len(set(embedding_models)) != len(embedding_models):
        raise ValueError("Select at least one distinct embedding model.")
    if not set(embedding_models).issubset(EMBEDDING_MODELS):
        raise ValueError("Unknown embedding model in the comparison grid.")
    if dev_report_path is not None and split != "held-out":
        raise ValueError("A development report can select a configuration for held-out evaluation only.")

    corpus_dir = Path(corpus_dir)
    sources = {path.stem: path.read_text(encoding="utf-8").strip() for path in corpus_dir.glob("*.md")}
    source_revisions = {key: hashlib.sha256(text.encode("utf-8")).hexdigest() for key, text in sources.items()}
    raw_dataset = Path(dataset_path or corpus_dir / "retrieval-cases.json").read_bytes()
    # Normalize repository line endings so the report remains comparable after checkout on Windows.
    dataset_bytes = raw_dataset.replace(b"\r\n", b"\n")
    dataset = json.loads(dataset_bytes)
    dataset_digest = hashlib.sha256(dataset_bytes).hexdigest()
    cases = _validate_cases(dataset, sources, split)
    reference = None
    if dev_report_path is not None:
        reference = json.loads(Path(dev_report_path).read_text(encoding="utf-8"))
        if reference["split"] != "dev" or reference["dataset_sha256"] != dataset_digest or reference["top_k"] != top_k:
            raise ValueError("Use a development report for the same dataset revision and cutoff.")

    rows = []
    grid = itertools.product(("fixed", "recursive"), (256, 512), embedding_models)
    with TemporaryDirectory(prefix="procureflow-retrieval-") as storage:
        for chunking, chunk_size, model in grid:
            config = IndexConfig(chunking, chunk_size, model)
            expected_chunks = {
                (source, index): quote
                for source, text in sources.items()
                for index, quote in enumerate(chunk_text(text, config), start=1)
            }
            with closing(PolicyIndex(
                corpus_dir, config=config, persist_dir=storage, local_files_only=local_files_only,
            )) as index:
                manifest = index.manifest()
                for retrieval in RETRIEVAL_MODES:
                    # Keep initial query setup out of measured search latency.
                    index.search("procurement policy", top_k, retrieval=retrieval)
                    observations = [
                        _measure(index, case, top_k, retrieval, expected_chunks, source_revisions) for case in cases
                    ]
                    rows.append({
                        **manifest,
                        "configuration": {**asdict(config), "retrieval": retrieval},
                        "indexing_ms": round(index.indexing_ms, 3),
                        **_aggregate(observations),
                        "observations": observations,
                    })

    selected = None
    if split == "dev":
        selected = max(rows, key=lambda row: (row["ndcg"], row["mrr"], row["mean_recall"]))["configuration"]
    elif reference is not None:
        selected = reference["selected_configuration"]
        identified = [row for row in rows if row["configuration"] == selected]
        reference_rows = [row for row in reference["configurations"] if row["configuration"] == selected]
        if len(identified) != 1 or len(reference_rows) != 1:
            raise ValueError("The development selection is outside the held-out evaluation grid.")
        if identified[0]["index_fingerprint"] != reference_rows[0]["index_fingerprint"]:
            raise ValueError("The development selection was indexed from a different corpus or model revision.")

    environment = {
        "platform": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "chromadb": chromadb.__version__,
        "numpy": np.__version__,
    }
    if set(embedding_models).intersection(NEURAL_MODELS):
        environment.update({name: version(name) for name in ("sentence-transformers", "transformers", "torch")})

    return {
        "schema_version": 2,
        "dataset_version": dataset["version"],
        "dataset_sha256": dataset_digest,
        "revision": revision,
        "split": split,
        "top_k": top_k,
        "case_count": len(cases),
        "answerable_cases": sum(bool(case["source_ids"]) for case in cases),
        "irrelevant_cases": sum(not case["source_ids"] for case in cases),
        "case_categories": dict(Counter(case.get("category", "unspecified") for case in cases)),
        "method": "Rank Chroma-stored vectors by cosine or MMR and score labeled policy source IDs at the cutoff.",
        "selection_rule": "On development data maximize nDCG, then MRR, then Recall, with ties in grid order.",
        "selected_configuration": selected,
        "run_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": environment,
        "configurations": rows,
    }


def _validate_cases(dataset: dict, sources: dict[str, str], split: str) -> list[dict]:
    cases = dataset["cases"]
    ids = set()
    queries = set()
    for case in cases:
        query = case["query"].strip().casefold()
        labels = case["source_ids"]
        if case["split"] not in {"dev", "held-out"} or not query or case["id"] in ids or query in queries:
            raise ValueError(f"Invalid or duplicate retrieval case {case['id']}.")
        if len(labels) != len(set(labels)) or not set(labels).issubset(sources):
            raise ValueError(f"Invalid source labels for {case['id']}.")
        ids.add(case["id"])
        queries.add(query)
    selected = [case for case in cases if case["split"] == split]
    if not any(case["source_ids"] for case in selected):
        raise ValueError(f"No answerable retrieval cases found for {split}.")
    return selected


def _measure(
    index: PolicyIndex, case: dict, top_k: int, retrieval: str,
    expected_chunks: dict[tuple[str, int], str], source_revisions: dict[str, str],
) -> dict:
    start = time.perf_counter()
    results = index.search(case["query"], top_k=top_k, retrieval=retrieval)
    latency_ms = (time.perf_counter() - start) * 1000
    retrieved = [row["source_id"] for row in results]
    citations_correct = sum(
        row["quote"] == expected_chunks.get((row["source_id"], row["chunk_index"]))
        and row["source_revision"] == source_revisions.get(row["source_id"])
        and row["citation_id"] == f"{row['source_id']}#{row['chunk_index']:03d}"
        for row in results
    )
    expected = set(case["source_ids"])
    seen = set()
    relevant_ranks = []
    for rank, source in enumerate(retrieved, start=1):
        if source in expected and source not in seen:
            relevant_ranks.append(rank)
            seen.add(source)

    scores = dict.fromkeys(RANKING_METRICS)
    if expected:
        dcg = sum(1 / math.log2(rank + 1) for rank in relevant_ranks)
        ideal_dcg = sum(1 / math.log2(rank + 1) for rank in range(1, min(top_k, len(expected)) + 1))
        scores = {
            "recall": len(seen) / len(expected),
            "precision": len(seen) / top_k,
            "reciprocal_rank": 1 / relevant_ranks[0] if relevant_ranks else 0.0,
            "hit": int(bool(relevant_ranks)),
            "ndcg": dcg / ideal_dcg,
        }
    return {
        "case_id": case["id"],
        "category": case.get("category", "unspecified"),
        "expected_source_ids": sorted(expected),
        "retrieved_source_ids": retrieved,
        **scores,
        "abstained": not results,
        "citations_total": len(results),
        "citations_correct": citations_correct,
        "latency_ms": round(latency_ms, 3),
    }


def _aggregate(rows: list[dict]) -> dict:
    answerable = [row for row in rows if row["expected_source_ids"]]
    irrelevant = [row for row in rows if not row["expected_source_ids"]]
    citation_count = sum(row["citations_total"] for row in rows)
    latencies = [row["latency_ms"] for row in rows]
    return {
        "mean_recall": round(statistics.mean(row["recall"] for row in answerable), 4),
        "mean_precision": round(statistics.mean(row["precision"] for row in answerable), 4),
        "mrr": round(statistics.mean(row["reciprocal_rank"] for row in answerable), 4),
        "hit_rate": round(statistics.mean(row["hit"] for row in answerable), 4),
        "ndcg": round(statistics.mean(row["ndcg"] for row in answerable), 4),
        "citation_correctness": (
            round(sum(row["citations_correct"] for row in rows) / citation_count, 4) if citation_count else None
        ),
        "no_answer_accuracy": round(statistics.mean(row["abstained"] for row in irrelevant), 4) if irrelevant else None,
        "median_latency_ms": round(statistics.median(latencies), 3),
        "p95_latency_ms": round(float(np.percentile(latencies, 95)), 3),
    }


def render_comparison(report: dict) -> str:
    top_k = report["top_k"]
    rows = [
        f"# Policy retrieval evaluation · {report['split']}",
        "",
        (
            f"Dataset {report['dataset_version']} · {report['run_utc']} · {report['case_count']} cases "
            f"({report['answerable_cases']} answerable, {report['irrelevant_cases']} irrelevant)."
        ),
        "",
        f"Cutoff {top_k}. See the JSON report for the full run manifest and per-case observations.",
        "",
        "| Model | Chunking | Characters | Ranking | Recall | Precision | MRR | Hit rate | nDCG | Citation correctness | No-answer accuracy | Median ms | P95 ms | Index ms | Chunks |",
        "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for result in report["configurations"]:
        config = result["configuration"]
        metrics = [result[key] for key in (
            "mean_recall", "mean_precision", "mrr", "hit_rate", "ndcg", "citation_correctness",
            "no_answer_accuracy", "median_latency_ms", "p95_latency_ms", "indexing_ms", "indexed_chunks",
        )]
        fields = [config["embedding_model"], config["chunking"], config["chunk_size"], config["retrieval"], *metrics]
        rows.append("| " + " | ".join("—" if field is None else str(field) for field in fields) + " |")
    selected = report["selected_configuration"]
    if selected is not None:
        rows.extend(["", "Configuration selected on development data", "", "```json", json.dumps(selected, indent=2), "```"])
    return "\n".join(rows) + "\n"
