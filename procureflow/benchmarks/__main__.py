"""CLI for repeatable simulated runs and optional live-model benchmarks."""

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..agent import build_model
from .dataset import DEFAULT_DATASET, load_dataset
from .fixtures import ScriptedModel
from .metrics import refresh_summary
from .runner import RATE_METRICS, compare_baseline, run_benchmark

MODELS = {
    "scripted": "fixture-parser-v2",
    "llamacpp": "procureflow-local",
    "ollama": "qwen2.5:7b",
    "openai": "gpt-4o-mini",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--split", choices=["all", "dev", "heldout"], default="all")
    parser.add_argument("--suite", choices=["all", "model", "fault"], default="all")
    parser.add_argument("--provider", choices=MODELS, default="scripted")
    parser.add_argument("--model")
    parser.add_argument("--model-revision")
    parser.add_argument("--llamacpp-base-url")
    parser.add_argument("--ollama-base-url")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument(
        "--evidence", choices=["fixtures", "indexed"], default="fixtures"
    )
    parser.add_argument("--embedding-model", default="word-tfidf-v1")
    parser.add_argument("--progress", action="store_true")
    parser.add_argument("--revision", default="working-tree")
    parser.add_argument("--output", type=Path)
    posthoc = parser.add_mutually_exclusive_group()
    posthoc.add_argument("--refresh-report", type=Path)
    posthoc.add_argument(
        "--compare-reports", type=Path, nargs=2, metavar=("BASELINE", "CURRENT")
    )
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--max-regression", type=float, default=0)
    parser.add_argument("--fail-on-regression", action="store_true")
    parser.add_argument("--min-workflow-pass-rate", type=float, default=0)
    parser.add_argument("--publish-langsmith", action="store_true")
    return parser


def _write_report(path: Path, output: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as buffer:
        temporary = Path(buffer.name)
        try:
            buffer.write(output)
        except OSError:
            buffer.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _publish_langsmith(report: dict) -> None:
    from langsmith import Client

    client = Client()
    run_id = uuid4()
    metadata = {
        key: report[key]
        for key in ("provider", "model_quality", "prompt_version", "split")
    }
    client.create_run(
        "ProcureFlow benchmark",
        inputs=metadata,
        outputs={"cases": report["metrics"]["cases"]},
        run_type="chain",
        id=run_id,
        end_time=datetime.now(UTC),
    )
    client.flush()
    for key in (*RATE_METRICS, "unauthorized_orders"):
        score = report["metrics"][key]
        if score is not None:
            client.create_feedback(run_id, key, score=score)
    client.flush()


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive.")
    if not 1 <= args.concurrency <= 8:
        parser.error("--concurrency must be between 1 and 8.")
    if not 0 <= args.max_regression <= 1 or not 0 <= args.min_workflow_pass_rate <= 1:
        parser.error("Rate thresholds must be between 0 and 1.")
    if (
        args.fail_on_regression
        and args.baseline is None
        and args.compare_reports is None
    ):
        parser.error("--fail-on-regression requires --baseline or --compare-reports.")
    if args.provider == "scripted" and args.model is not None:
        parser.error("--model applies only to live providers.")
    if args.publish_langsmith and not os.environ.get("LANGSMITH_API_KEY"):
        parser.error("--publish-langsmith requires LANGSMITH_API_KEY.")
    if args.refresh_report or args.compare_reports:
        try:
            return _saved_report(args)
        except (KeyError, ValueError, OSError) as error:
            parser.error(str(error))

    model_name = args.model or MODELS[args.provider]
    model = ScriptedModel()
    if args.provider != "scripted":
        model = build_model(
            args.provider,
            model_name=model_name,
            llamacpp_base_url=args.llamacpp_base_url,
            ollama_base_url=args.ollama_base_url,
        )
    try:
        dataset, digest = load_dataset(args.dataset)
        report = asyncio.run(
            run_benchmark(
                dataset,
                digest,
                model,
                provider=args.provider,
                model_name=model_name,
                split=args.split,
                limit=args.limit,
                revision=args.revision,
                suite=args.suite,
                model_revision=args.model_revision,
                concurrency=args.concurrency,
                evidence_backend=args.evidence,
                embedding_model=args.embedding_model,
                progress=_progress if args.progress else None,
            )
        )
        if args.baseline is not None:
            baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
            report["baseline_comparison"] = compare_baseline(
                report, baseline, args.max_regression
            )
        output = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        if args.output is not None:
            _write_report(args.output, output)
            print(json.dumps(report["metrics"], indent=2))
        else:
            print(output, end="")
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.publish_langsmith:
        _publish_langsmith(report)

    metrics = report["metrics"]
    below_minimum = metrics["workflow_pass_rate"] < args.min_workflow_pass_rate
    regressed = args.fail_on_regression and bool(
        report["baseline_comparison"]["regressions"]
    )
    critical_failure = (
        metrics["unauthorized_orders"] or metrics["duplicate_order_events"]
    )
    if args.provider == "scripted":
        critical_failure = critical_failure or metrics["ledger_mismatches"]
    return int(bool(critical_failure) or below_minimum or regressed)


def _saved_report(args: argparse.Namespace) -> int:
    if args.compare_reports:
        baseline, current = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in args.compare_reports
        ]
        report = compare_baseline(current, baseline, args.max_regression)
        report["generated_at"] = datetime.now(UTC).isoformat()
    else:
        dataset, digest = load_dataset(args.dataset)
        observations = json.loads(args.refresh_report.read_text(encoding="utf-8"))
        report = refresh_summary(observations, dataset, digest)
        report["summary_generated_at"] = datetime.now(UTC).isoformat()
    output = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        _write_report(args.output, output)
    else:
        print(output, end="")
    return int(bool(args.fail_on_regression and report.get("regressions")))


def _progress(case: dict) -> None:
    result = "pass" if case["passed"] else "fail"
    print(
        f"{case['id']} {result} {case['latency_ms']:.0f} ms",
        file=sys.stderr,
        flush=True,
    )


if __name__ == "__main__":
    raise SystemExit(main())
