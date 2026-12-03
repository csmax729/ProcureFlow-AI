import json
import threading
import unittest
from http.client import HTTPConnection

from procureflow.api import build_server
from procureflow.evaluation import SAMPLE_REQUEST
from procureflow.workflow import ProcureFlow


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = build_server(ProcureFlow(), port=0)
        cls.addClassCleanup(cls.server.server_close)
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()
        cls.addClassCleanup(cls.worker.join)
        cls.addClassCleanup(cls.server.shutdown)

    def call(self, method, path, body=None):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            payload = json.dumps(body) if body is not None else None
            client.request(method, path, body=payload, headers={"Content-Type": "application/json"})
            response = client.getresponse()
            self.assertEqual(response.getheader("Content-Type"), "application/json")
            return response.status, json.load(response)
        finally:
            client.close()

    def test_approval_and_order_through_api(self):
        status, request = self.call("POST", "/requests", SAMPLE_REQUEST)
        self.assertEqual(status, 200)
        self.assertEqual(request["status"], "pending_approval")
        path = f"/requests/{request['request_id']}"
        self.assertEqual(self.call("POST", f"{path}/decision", {"actor": "another-employee", "approved": True})[0], 403)
        self.assertIsNone(self.call("GET", path)[1]["order_id"])

        status, order = self.call("POST", f"{path}/decision", {"actor": request["approver"], "approved": True})
        self.assertEqual(status, 200)
        self.assertEqual(order["order_id"], "po-engineering-laptops")
        self.assertIn(order, self.call("GET", "/requests")[1])

    def test_json_errors_for_invalid_and_missing_requests(self):
        self.assertEqual(self.call("GET", "/health")[0], 200)
        self.assertEqual(self.call("GET", "/requests/Invalid-ID")[0], 400)
        self.assertEqual(self.call("GET", "/requests/no-such-id")[0], 404)
        self.assertEqual(self.call("POST", "/requests", {"quantity": 1})[0], 400)
