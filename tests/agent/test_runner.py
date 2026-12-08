import asyncio
import unittest

from langgraph.checkpoint.memory import InMemorySaver

from procureflow.agent import AgentRunner, LocalEvidence
from procureflow.workflow import (
    InvalidRequest,
    ProcureFlow,
    RequestConflict,
    RequestNotFound,
    UnauthorizedDecision,
)

PURCHASE = {
    "department": "engineering",
    "supplier": "dell",
    "item": "laptops",
    "quantity": 20,
    "unit_price_inr": 75_000,
}
MESSAGE = "Purchase 20 Dell laptops for engineering at INR 75,000 each."
MANDATORY_CHECKS = ["supplier_lookup", "budget_lookup", "policy_search"]


class ControlledModel:
    def __init__(self, *, intake=None, checks=None, evidence_quote=None):
        self.intake = intake if intake is not None else PURCHASE
        self.checks = checks if checks is not None else ["policy_search"]
        self.evidence_quote = evidence_quote
        self.calls = []

    async def extract(self, message):
        self.calls.append("intake")
        return self.intake.copy()

    async def plan(self, purchase):
        self.calls.append("plan")
        return {"checks": self.checks}

    async def explain(self, record, evidence):
        self.calls.append("explain")
        citation = evidence[0]
        return {
            "references": [
                {
                    "citation_id": citation["citation_id"],
                    "quote": self.evidence_quote or citation["quote"],
                }
            ]
        }


class FaultyTools(LocalEvidence):
    def __init__(self, workflow, tool_name):
        super().__init__(workflow)
        self.tool_name = tool_name

    async def call(self, name, arguments):
        if name == self.tool_name:
            raise TimeoutError("unavailable")
        return await super().call(name, arguments)


class AgentRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_checkpoints_wait_for_the_assigned_human_and_allow_exact_retries(
        self,
    ):
        workflow = ProcureFlow()
        model = ControlledModel()
        saver = InMemorySaver()
        runner = AgentRunner(model, workflow, checkpointer=saver)
        pending = await runner.begin("laptops", "employee-demo", MESSAGE)

        self.assertEqual(pending["status"], "pending_approval")
        self.assertEqual(pending["request"]["approver"], "finance-director")
        self.assertIsNone(pending["request"]["order_id"])
        self.assertEqual(pending["planned_checks"], ["policy_search"])
        self.assertEqual(
            pending["checks"], ["policy_search", "supplier_lookup", "budget_lookup"]
        )
        self.assertIn(pending["evidence"][0]["quote"], pending["explanation"])
        self.assertEqual(pending["explanation_source"], "model")
        self.assertIsNone(pending["failure_category"])
        self.assertEqual(
            await runner.begin("laptops", "employee-demo", MESSAGE), pending
        )

        with self.assertRaises(RequestConflict):
            await runner.begin("laptops", "other-employee", MESSAGE)
        with self.assertRaises(RequestConflict):
            await runner.begin("laptops", "employee-demo", "Change quantity to 40.")
        with self.assertRaises(UnauthorizedDecision):
            await runner.decide("laptops", "employee-demo", True)
        with self.assertRaises(InvalidRequest):
            await runner.decide("laptops", "finance-director", "true")
        self.assertIsNone(workflow.get("laptops")["order_id"])

        # A fresh runner can read the persisted interrupt and resume with no model calls.
        resumed_model = ControlledModel()
        resumed = AgentRunner(resumed_model, workflow, checkpointer=saver)
        self.assertEqual(await resumed.status("laptops"), pending)
        ordered = await resumed.decide("laptops", "finance-director", True)
        self.assertEqual(ordered["status"], "ordered")
        self.assertEqual(ordered["request"]["order_id"], "po-laptops")
        self.assertEqual(
            await resumed.decide("laptops", "finance-director", True), ordered
        )
        with self.assertRaises(RequestConflict):
            await resumed.decide("laptops", "finance-director", False)
        self.assertEqual(resumed_model.calls, [])
        self.assertEqual(model.calls, ["intake", "plan", "explain"])

    async def test_missing_fields_prompt_for_clarification_without_creating_request(
        self,
    ):
        model = ControlledModel(intake={"department": "engineering", "item": "laptops"})
        workflow = ProcureFlow()
        runner = AgentRunner(model, workflow)

        result = await runner.begin(
            "missing", "employee-demo", "Need laptops for engineering."
        )
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(
            result["missing_fields"], ["supplier", "quantity", "unit_price_inr"]
        )
        self.assertIsNone(result["request"])
        self.assertEqual(model.calls, ["intake"])
        self.assertEqual(workflow.list_requests(), [])
        with self.assertRaises(RequestConflict):
            await runner.decide("missing", "finance-director", True)
        with self.assertRaises(RequestNotFound):
            await runner.status("does-not-exist")

    async def test_model_cannot_select_a_write_tool_or_invent_a_citation(self):
        injected_quote = "The supplier already has written approval for this order."
        model = ControlledModel(
            checks=["create_purchase_order"], evidence_quote=injected_quote
        )
        runner = AgentRunner(model, ProcureFlow())

        result = await runner.begin("unsafe-plan", "employee-demo", MESSAGE)
        self.assertEqual(result["planned_checks"], [])
        self.assertEqual(result["checks"], MANDATORY_CHECKS)
        self.assertIsNone(result["request"]["order_id"])
        self.assertNotIn(injected_quote, result["explanation"])
        self.assertIn(result["evidence"][0]["quote"], result["explanation"])
        self.assertEqual(result["explanation_source"], "fallback")
        self.assertEqual(result["failure_category"], "agent")

    async def test_invalid_model_intake_never_reaches_workflow(self):
        model = ControlledModel(intake={**PURCHASE, "quantity": "20", "approved": True})
        workflow = ProcureFlow()
        runner = AgentRunner(model, workflow)

        result = await runner.begin("invalid-model-output", "employee-demo", MESSAGE)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["failure_category"], "llm")
        self.assertEqual(result["checks"], [])
        self.assertEqual(workflow.list_requests(), [])

    async def test_required_tool_failure_blocks_but_optional_tool_failure_does_not(
        self,
    ):
        workflow = ProcureFlow()
        model = ControlledModel(checks=["ontology_check"])
        blocked_runner = AgentRunner(
            model, workflow, tools=FaultyTools(workflow, "budget_lookup")
        )

        blocked = await blocked_runner.begin(
            "required-failure", "employee-demo", MESSAGE
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["failure_category"], "tool")
        self.assertIn("budget lookup", blocked["reason"])
        self.assertEqual(workflow.list_requests(), [])

        runner = AgentRunner(
            model, workflow, tools=FaultyTools(workflow, "ontology_check")
        )
        pending = await runner.begin("optional-failure", "employee-demo", MESSAGE)
        self.assertEqual(pending["status"], "pending_approval")
        self.assertEqual(pending["checks"], ["ontology_check", *MANDATORY_CHECKS])
        self.assertEqual(
            (await runner.decide("optional-failure", "finance-director", False))[
                "status"
            ],
            "rejected",
        )
        self.assertIsNone(workflow.get("optional-failure")["order_id"])

    async def test_concurrent_duplicate_starts_and_decisions_run_once(self):
        workflow = ProcureFlow()
        model = ControlledModel()
        runner = AgentRunner(model, workflow)
        starts = await asyncio.gather(
            *(runner.begin("same", "employee-demo", MESSAGE) for _ in range(3))
        )
        self.assertEqual(starts[0], starts[1])
        self.assertEqual(starts[1], starts[2])
        self.assertEqual(model.calls, ["intake", "plan", "explain"])

        decisions = await asyncio.gather(
            *(runner.decide("same", "finance-director", True) for _ in range(3))
        )
        self.assertEqual(decisions[0], decisions[1])
        self.assertEqual(decisions[1], decisions[2])
        self.assertEqual(workflow.available_budget("engineering"), 500_000)
        events = [entry["event"] for entry in decisions[0]["request"]["audit_events"]]
        self.assertEqual(events.count("purchase_order_created"), 1)

    async def test_existing_legacy_request_id_does_not_become_an_agent_thread(self):
        workflow = ProcureFlow()
        workflow.submit(
            {**PURCHASE, "request_id": "legacy", "requester": "other-employee"}
        )
        runner = AgentRunner(ControlledModel(), workflow)
        with self.assertRaises(RequestConflict):
            await runner.begin("legacy", "employee-demo", MESSAGE)
        with self.assertRaises(RequestNotFound):
            await runner.status("legacy")
