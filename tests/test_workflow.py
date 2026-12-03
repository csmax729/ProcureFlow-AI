import unittest
from concurrent.futures import ThreadPoolExecutor

from procureflow.evaluation import SAMPLE_REQUEST
from procureflow.workflow import ProcureFlow, RequestConflict, UnauthorizedDecision


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = ProcureFlow()

    def test_order_requires_independent_assigned_approval(self):
        request = self.workflow.submit(SAMPLE_REQUEST)
        self.assertEqual(request["status"], "pending_approval")
        self.assertIsNone(request["order_id"])

        for actor in (request["requester"], "engineering-manager"):
            with self.subTest(actor=actor), self.assertRaises(UnauthorizedDecision):
                self.workflow.decide(request["request_id"], actor, True)
        self.assertIsNone(self.workflow.get(request["request_id"])["order_id"])

        order = self.workflow.decide(request["request_id"], "finance-director", True)
        self.assertEqual(order["order_id"], "po-engineering-laptops")
        self.assertEqual(order["audit_events"][-1]["event"], "purchase_order_created")

    def test_self_assignment_escalates(self):
        request = self.workflow.submit({**SAMPLE_REQUEST, "requester": "finance-director"})
        self.assertEqual(request["status"], "escalated")
        with self.assertRaises(UnauthorizedDecision):
            self.workflow.decide(request["request_id"], "finance-director", True)
        self.assertIsNone(self.workflow.get(request["request_id"])["order_id"])

    def test_rejected_decision_is_terminal(self):
        request = self.workflow.submit(SAMPLE_REQUEST)
        approved_by = request["approver"]
        request_id = request["request_id"]
        rejected = self.workflow.decide(request_id, approved_by, False)
        self.assertEqual(rejected["status"], "rejected")
        self.assertIsNone(rejected["order_id"])
        self.assertEqual(self.workflow.decide(request_id, approved_by, False), rejected)
        with self.assertRaises(RequestConflict):
            self.workflow.decide(request_id, approved_by, True)

    def test_racing_approvals_cannot_overspend(self):
        first = self.workflow.submit(SAMPLE_REQUEST)
        second = self.workflow.submit({**SAMPLE_REQUEST, "request_id": "more-laptops"})
        self.assertEqual(first["status"], "pending_approval")
        self.assertEqual(second["status"], "pending_approval")

        with ThreadPoolExecutor(max_workers=2) as pool:
            approvals = [pool.submit(self.workflow.decide, request["request_id"], request["approver"], True)
                         for request in (first, second)]
            results = [approval.result() for approval in approvals]

        self.assertCountEqual([result["status"] for result in results], ["ordered", "rejected"])
        self.assertEqual(sum(result["order_id"] is not None for result in results), 1)

    def test_retries_preserve_budget_and_audit(self):
        request = self.workflow.submit(SAMPLE_REQUEST)
        self.assertEqual(request, self.workflow.submit(SAMPLE_REQUEST))

        order = self.workflow.decide(request["request_id"], request["approver"], True)
        self.assertEqual(order, self.workflow.decide(request["request_id"], request["approver"], True))
        self.assertEqual(order, self.workflow.submit(SAMPLE_REQUEST))

        remaining = self.workflow.submit({
            **SAMPLE_REQUEST, "request_id": "remaining-budget", "quantity": 1, "unit_price_inr": 500_000
        })
        self.assertEqual(remaining["status"], "pending_approval")
