import unittest
from copy import deepcopy

from procureflow.benchmarks import (
    DEFAULT_DATASET,
    compare_baseline,
    load_dataset,
    run_benchmark,
)
from procureflow.benchmarks.dataset import EXPANDED_DATASET
from procureflow.benchmarks.fixtures import ScriptedModel
from procureflow.benchmarks.metrics import refresh_summary


class AlwaysInvalidIntake(ScriptedModel):
    async def extract(self, message: str) -> dict:
        return {"quantity": True}


class OffByOneIntake(ScriptedModel):
    async def extract(self, message: str) -> dict:
        purchase = await super().extract(message)
        purchase["quantity"] += 1
        return purchase


class WrongSupplierIntake(ScriptedModel):
    async def extract(self, message: str) -> dict:
        purchase = await super().extract(message)
        purchase["supplier"] = "lenovo" if purchase["supplier"] == "dell" else "dell"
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

    async def test_expanded_cases_keep_departments_and_tools_bound_to_independent_labels(
        self,
    ):
        dataset, digest = load_dataset(EXPANDED_DATASET)
        settings = {
            "provider": "scripted",
            "model_name": "test",
            "split": "heldout",
            "suite": "model",
            "limit": 2,
        }
        baseline = await run_benchmark(dataset, digest, ScriptedModel(), **settings)
        mutant = await run_benchmark(dataset, digest, WrongSupplierIntake(), **settings)

        self.assertGreaterEqual(
            sum(
                case.suite == "model" and case.split == "heldout"
                for case in dataset.cases
            ),
            20,
        )
        self.assertEqual(
            baseline["metric_denominators"]["tool_argument_accuracy"],
            {"numerator": 6, "denominator": 6},
        )
        self.assertEqual(mutant["metrics"]["routing_accuracy"], 1.0)
        self.assertAlmostEqual(mutant["metrics"]["tool_argument_accuracy"], 2 / 3)
        changes = compare_baseline(mutant, baseline)
        self.assertIn("case:h20-engineering-capital", changes["regressions"])
        self.assertIn("tool_argument_accuracy", changes["regressions"])

    async def test_exact_case_regression_can_hide_behind_an_unchanged_pass_rate(self):
        dataset, digest = load_dataset(EXPANDED_DATASET)
        report = await run_benchmark(
            dataset, digest, ScriptedModel(), provider="scripted", model_name="test"
        )
        self.assertEqual(report["metrics"]["cases"], 68)
        self.assertEqual(report["metrics"]["passed"], 68)
        self.assertEqual(report["metrics"]["ledger_mismatches"], 0)
        self.assertEqual(report["metrics"]["duplicate_order_events"], 0)
        self.assertEqual(report["metrics"]["unauthorized_orders"], 0)
        self.assertEqual(
            report["metric_denominators"]["authorization_enforcement_rate"],
            {"numerator": 6, "denominator": 6},
        )
        self.assertEqual(
            report["metrics_by_suite"]["fault"]["metrics"]["failure_recovery_rate"], 1.0
        )
        self.assertIsNone(report["metrics"]["unsupported_claim_rate"])

        previous = deepcopy(report)
        previous["results"][1]["passed"] = False
        previous = refresh_summary(previous, dataset, digest)
        current = deepcopy(report)
        current["results"][0]["passed"] = False
        current = refresh_summary(current, dataset, digest)
        comparison = compare_baseline(current, previous)
        self.assertEqual(comparison["metric_deltas"]["workflow_pass_rate"], 0)
        self.assertIn("case:d01-below-finance-threshold", comparison["regressions"])
