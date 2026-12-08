"""Run separately labeled authenticated and durable integration scenarios."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from .__main__ import _write_report
from .dataset import EXPANDED_DATASET


class IntegrationResults:
    def __init__(self) -> None:
        self.tests: dict[str, str] = {}

    def pytest_runtest_logreport(self, report) -> None:
        if report.failed:
            self.tests[report.nodeid] = "failed"
        elif report.skipped:
            self.tests.setdefault(report.nodeid, "skipped")
        elif report.when == "call":
            self.tests.setdefault(report.nodeid, "passed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--revision", default="working-tree")
    parser.add_argument("--require-all", action="store_true")
    args = parser.parse_args()

    import pytest

    data = (EXPANDED_DATASET / "platform.json").read_bytes()
    dataset = json.loads(data)
    recorder = IntegrationResults()
    selectors = [case["selector"] for case in dataset["scenarios"]]
    exit_code = pytest.main(
        [
            "-q",
            "--tb=short",
            "--disable-plugin-autoload",
            "-p",
            "pytest_asyncio.plugin",
            *selectors,
        ],
        plugins=[recorder],
    )

    results = [
        {
            **case,
            "test_outcomes": {
                node: outcome
                for node, outcome in recorder.tests.items()
                if node == case["selector"] or node.startswith(f"{case['selector']}[")
            },
        }
        for case in dataset["scenarios"]
    ]
    counts = Counter(recorder.tests.values())
    missing = sum(not case["test_outcomes"] for case in results)
    payload = (
        json.dumps(
            {
                "schema_version": 1,
                "suite": "authenticated-platform-integration",
                "dataset_version": dataset["version"],
                "dataset_sha256": hashlib.sha256(data).hexdigest(),
                "revision": args.revision,
                "generated_at": datetime.now(UTC).isoformat(),
                "scenarios": len(results),
                "collected_outcomes": len(recorder.tests),
                "passed": counts["passed"],
                "failed": counts["failed"],
                "skipped": counts["skipped"],
                "unobserved_scenarios": missing,
                "results": results,
            },
            indent=2,
        )
        + "\n"
    )
    if args.output:
        _write_report(args.output, payload)
    else:
        print(payload, end="")
    return int(exit_code or bool(args.require_all and (missing or counts["skipped"])))


if __name__ == "__main__":
    raise SystemExit(main())
