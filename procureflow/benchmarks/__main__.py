"""CLI for repeatable simulated runs and optional live-model benchmarks."""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..agent import build_model
from .dataset import DEFAULT_DATASET, load_dataset
from .fixtures import ScriptedModel
from .runner import RATE_METRICS, compare_baseline, run_benchmark

MODELS = {
    "scripted": "fixture-parser-v1",
    "llamacpp": "procureflow-local",
    "ollama": "qwen2.5:7b",
    "openai": "gpt-4o-mini",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--split", choices=["all", "dev", "heldout"], default="all")
    parser.add_argument("--provider", choices=MODELS, default="scripted")
    parser.add_argument("--model")
    parser.add_argument("--llamacpp-base-url")
    parser.add_argument("--ollama-base-url")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--revision", default="working-tree")
    parser.add_argument("--output", type=Path)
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
    if not 0 <= args.max_regression <= 1 or not 0 <= args.min_workflow_pass_rate <= 1:
        parser.error("Rate thresholds must be between 0 and 1.")
    if args.fail_on_regression and args.baseline is None:
        parser.error("--fail-on-regression requires --baseline.")
    if args.provider == "scripted" and args.model is not None:
        parser.error("--model applies only to live providers.")
    if args.publish_langsmith and not os.environ.get("LANGSMITH_API_KEY"):
        parser.error("--publish-langsmith requires LANGSMITH_API_KEY.")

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
    return int(metrics["unauthorized_orders"] > 0 or below_minimum or regressed)


if __name__ == "__main__":
    raise SystemExit(main())
