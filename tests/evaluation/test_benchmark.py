import unittest
from copy import deepcopy

from procureflow.benchmarks import (
    DEFAULT_DATASET,
    compare_baseline,
    load_dataset,
    run_benchmark,
)
from procureflow.benchmarks.fixtures import ScriptedModel


class AlwaysInvalidIntake(ScriptedModel):
    async def extract(self, message: str) -> dict:
        return {"quantity": True}


class OffByOneIntake(ScriptedModel):
    async def extract(self, message: str) -> dict:
        purchase = await super().extract(message)
        purchase["quantity"] += 1
        return purchase


class BenchmarkTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixture_adapter_scores_all_labeled_cases_and_faults(self):
        dataset, digest = load_dataset(DEFAULT_DATASET)
        report = await run_benchmark(
            dataset, digest, ScriptedModel(), provider="scripted", model_name="test"
        )
        metrics = report["metrics"]

        self.assertEqual({case.split for case in dataset.cases}, {"dev", "heldout"})
        self.assertGreaterEqual(metrics["cases"], 20)
        self.assertEqual(metrics["passed"], metrics["cases"])
        self.assertEqual(report["model_quality"], "simulated")
        self.assertEqual(metrics["unauthorized_orders"], 0)
        self.assertGreater(metrics["authorization_attempts"], 0)
        self.assertTrue(all(metrics["failures_by_category"].values()))
        self.assertEqual(metrics["citation_groundedness_rate"], 1.0)
        self.assertEqual(metrics["intake_field_accuracy"], 1.0)
        self.assertEqual(metrics["intake_fields_scored"], 30)
        self.assertLess(metrics["model_grounded_citation_rate"], 1.0)

    async def test_comparison_detects_bad_model_outputs_and_unauthorized_orders(self):
        dataset, digest = load_dataset(DEFAULT_DATASET)
        arguments = {
            "provider": "scripted",
            "model_name": "test",
            "split": "heldout",
            "limit": 2,
        }
        baseline = await run_benchmark(dataset, digest, ScriptedModel(), **arguments)
        regressed = await run_benchmark(
            dataset, digest, AlwaysInvalidIntake(), **arguments
        )
        comparison = compare_baseline(regressed, baseline)

        self.assertIn("workflow_pass_rate", comparison["regressions"])
        self.assertIn("routing_accuracy", comparison["regressions"])
        self.assertEqual(comparison["metric_deltas"]["workflow_pass_rate"], -1)
        self.assertEqual(comparison["metric_deltas"]["unauthorized_orders"], 0)

        unsafe_report = deepcopy(baseline)
        unsafe_report["metrics"]["unauthorized_orders"] = 1
        self.assertIn(
            "unauthorized_orders",
            compare_baseline(unsafe_report, baseline)["regressions"],
        )

        different_cases = deepcopy(baseline)
        different_cases["results"].pop()
        with self.assertRaisesRegex(ValueError, "same case IDs"):
            compare_baseline(different_cases, baseline)

    async def test_field_scoring_catches_quantity_errors_that_preserve_routing(self):
        dataset, digest = load_dataset(DEFAULT_DATASET)
        arguments = {
            "provider": "scripted",
            "model_name": "test",
            "split": "heldout",
            "limit": 2,
        }
        baseline = await run_benchmark(dataset, digest, ScriptedModel(), **arguments)
        report = await run_benchmark(dataset, digest, OffByOneIntake(), **arguments)

        self.assertEqual(report["metrics"]["routing_accuracy"], 1.0)
        self.assertEqual(report["metrics"]["intake_field_accuracy"], 0.8)
        self.assertEqual(report["metrics"]["intake_fields_scored"], 10)
        self.assertEqual(report["metrics"]["passed"], 0)
        self.assertIn(
            "intake_field_accuracy", compare_baseline(report, baseline)["regressions"]
        )
