import copy
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from lakehouse_planner.planner import load_yaml
from lakehouse_planner.web_server import FormServer


ROOT = Path(__file__).resolve().parents[1]


class FormServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.policy = load_yaml(ROOT / "policies.yaml")
        self.server = FormServer(0, self.policy, self.state, ROOT / "examples" / "legacy_inventory.yaml")
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.example = load_yaml(ROOT / "examples" / "financial_transactions.yaml")

    def close_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def request(self, method, path, body=None, headers=None):
        with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as connection:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()

    def submit(self, table, **header_overrides):
        headers = {
            "Origin": self.server.origin,
            "Content-Type": "application/json",
            "X-Form-Token": self.server.csrf_token,
        }
        headers.update(header_overrides)
        return self.request("POST", "/api/submit", json.dumps({"actor": "analyst", "table": table}), headers)

    def test_form_submission_creates_metadata_and_reports_unchanged(self):
        status, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Request a table", body)
        status, body = self.request("GET", "/api/options")
        self.assertEqual(status, 200)
        self.assertIn("regulated", json.loads(body)["products"])
        status, body = self.submit(self.example["table"])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "created")
        with closing(sqlite3.connect(self.state / "regulated__prod.sqlite3")) as connection:
            self.assertEqual(
                connection.execute("SELECT created_by, purpose FROM monitoring_table_metadata").fetchone(),
                ("analyst", "Customer loan applications"),
            )
        status, body = self.submit(self.example["table"])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "unchanged")

    def test_validation_failure_preserves_state_and_corrected_resubmission_succeeds(self):
        request = copy.deepcopy(self.example["table"])
        request["columns"][0]["type"] = "NOT_A_TYPE"
        status, body = self.submit(request)
        self.assertEqual(status, 400)
        self.assertIn("supported SQL type", json.loads(body)["error"])
        self.assertEqual(list(self.state.iterdir()), [])
        request["columns"][0]["type"] = "DECIMAL(2,3)"
        status, body = self.submit(request)
        self.assertEqual(status, 400)
        self.assertIn("decimal places cannot exceed total digits", json.loads(body)["error"])
        request["columns"][0]["type"] = "STRING"
        request["access"]["readers"] = ["consumer_analysts"]
        status, body = self.submit(request)
        self.assertEqual(status, 400)
        self.assertIn("not approved", json.loads(body)["error"])
        request["access"]["readers"] = ["lending_analysts"]
        status, body = self.submit(request)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "created")

    def test_legacy_inventory_report_does_not_block_and_is_not_used_for_regulated(self):
        table = load_yaml(ROOT / "examples" / "consumer_table.yaml")["table"]
        status, body = self.submit(table)
        self.assertEqual(status, 200)
        report = json.loads(body)["legacy_inventory_report"]
        self.assertEqual(report["coverage"], "unverified")
        self.assertEqual(report["tables"][1]["status"], "non_compliant")
        status, body = self.submit(self.example["table"])
        self.assertEqual(status, 200)
        self.assertIsNone(json.loads(body)["legacy_inventory_report"])

    def test_missing_legacy_inventory_fails_explicitly(self):
        self.server.legacy_inventory = None
        table = load_yaml(ROOT / "examples" / "consumer_table.yaml")["table"]
        status, body = self.submit(table)
        self.assertEqual(status, 400)
        self.assertIn("legacy inventory is not configured", json.loads(body)["error"])
        self.assertEqual(list(self.state.iterdir()), [])

    def test_rejects_cross_origin_wrong_host_and_invalid_token(self):
        for headers in (
            {"Origin": "http://example.test"},
            {"Host": "example.test"},
            {"X-Form-Token": "wrong"},
        ):
            with self.subTest(headers=headers):
                status, _ = self.submit(self.example["table"], **headers)
                self.assertEqual(status, 403)
        self.assertEqual(list(self.state.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
