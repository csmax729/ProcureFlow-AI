"""Run local synthetic evidence tools."""

import argparse
import json
from contextlib import closing
from pathlib import Path

from .knowledge import DEFAULT_ONTOLOGY, KnowledgeGraph
from .policies import DEFAULT_CORPUS, IndexConfig, PolicyIndex
from .retrieval_eval import compare_retrieval


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    index_args = argparse.ArgumentParser(add_help=False)
    index_args.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    index_args.add_argument("--chunking", choices=("fixed", "recursive"), default="recursive")
    index_args.add_argument("--chunk-size", type=int, default=420)
    index_args.add_argument("--embedding-model", choices=("word-tfidf-v1", "char-trigram-tfidf-v1"), default="word-tfidf-v1")
    index_args.add_argument("--retrieval", choices=("similarity", "mmr"), default="similarity")
    build = commands.add_parser("build", parents=[index_args], help="persist the generated policy index")
    build.add_argument("--persist-dir", type=Path, required=True)

    search = commands.add_parser("search", parents=[index_args], help="retrieve citations from the policy index")
    search.add_argument("query")
    search.add_argument("--persist-dir", type=Path)
    search.add_argument("--top-k", type=int, default=5)

    compare = commands.add_parser("compare", help="measure retrieval against labeled synthetic policies")
    compare.add_argument("--split", choices=("dev", "held-out"), default="dev")
    compare.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    compare.add_argument("--cases", type=Path)
    compare.add_argument("--top-k", type=int, default=5)
    compare.add_argument("--output", type=Path, help="write the measured JSON report")

    graph = commands.add_parser("validate-graph", help="validate the ontology and query a department")
    graph.add_argument("--ontology-dir", type=Path, default=DEFAULT_ONTOLOGY)
    graph.add_argument("--department", default="engineering")
    args = parser.parse_args()

    try:
        if args.command in {"build", "search"}:
            config = IndexConfig(args.chunking, args.chunk_size, args.embedding_model, args.retrieval)
            with closing(PolicyIndex(args.corpus, config=config, persist_dir=args.persist_dir)) as index:
                result = index.manifest()
                if args.command == "search":
                    result["results"] = index.search(args.query, top_k=args.top_k)
        elif args.command == "compare":
            result = compare_retrieval(split=args.split, top_k=args.top_k, corpus_dir=args.corpus, dataset_path=args.cases)
        else:
            knowledge = KnowledgeGraph(args.ontology_dir)
            result = {"conforms": knowledge.validation.conforms, "results": knowledge.evidence(args.department)}
        json_report = json.dumps(result, indent=2) + "\n"
        if args.command == "compare" and args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json_report, encoding="utf-8")
        else:
            print(json_report, end="")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
