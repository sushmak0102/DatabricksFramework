import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from lakehouse_planner.planner import PlanningError, create_run_plan, load_yaml
from lakehouse_planner.simulator import apply_local, check_access, monitoring_record, read_local


ROOT = Path(__file__).resolve().parents[1]


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.policy = load_yaml(ROOT / "policies.yaml")
        self.request = load_yaml(ROOT / "examples" / "financial_transactions.yaml")

    def test_create_writes_metadata_and_audits_each_grant_atomically(self):
        plan = apply_local(self.request, self.policy, self.state, "alice")
        self.assertEqual(plan["local_apply"]["status"], "created")
        self.assertFalse(plan["local_apply"]["actor_verified"])
        monitoring = monitoring_record(plan, self.state)
        self.assertEqual(monitoring["metadata"]["created_by"], "alice")
        self.assertEqual(monitoring["metadata"]["metrics"]["refresh_frequency"], "daily")
        self.assertEqual(len(monitoring["events"]), 3)
        with closing(sqlite3.connect(plan["local_apply"]["database"])) as connection:
            row = connection.execute(
                "SELECT monitoring_catalog, created_by, purpose, business_owner, cost_center, "
                "classification, metrics_json FROM monitoring_table_metadata"
            ).fetchone()
            self.assertEqual(row[:6], (
                "monitoring_regulated_prod", "alice", "Customer loan applications",
                "lending_engineering", "CC1001", "restricted",
            ))
            self.assertEqual(json.loads(row[6]), {"refresh_frequency": "daily"})
            events = connection.execute(
                "SELECT actor, event_type, details_json FROM audit_events ORDER BY event_id"
            ).fetchall()
            self.assertEqual([event[1] for event in events], [
                "table_created", "grant_created", "grant_created",
            ])
            self.assertTrue(all(event[0] == "alice" for event in events))
            self.assertEqual(
                {json.loads(event[2])["principal"] for event in events[1:]},
                {"lending_analysts", "lending_pipeline_sp"},
            )
            columns = connection.execute(
                'PRAGMA table_info("data__regulated_prod__lending__loan_applications")'
            ).fetchall()
            self.assertEqual([column[1] for column in columns], [
                "application_id", "customer_id", "annual_income", "application_date",
            ])

    def test_access_denies_unknown_principal_and_wrong_role(self):
        plan = apply_local(self.request, self.policy, self.state, "alice")
        self.assertTrue(check_access(plan, self.state, "lending_analysts", "read"))
        self.assertEqual(read_local(plan, self.state, "lending_analysts"), [])
        self.assertFalse(check_access(plan, self.state, "lending_analysts", "write"))
        self.assertTrue(check_access(plan, self.state, "lending_pipeline_sp", "write"))
        self.assertFalse(check_access(plan, self.state, "consumer_analysts", "read"))
        with self.assertRaisesRegex(PlanningError, "simulated read denied"):
            read_local(plan, self.state, "consumer_analysts")

    def test_identical_request_is_idempotent_and_drift_is_rejected(self):
        first = apply_local(self.request, self.policy, self.state, "alice")
        second = apply_local(self.request, self.policy, self.state, "bob")
        self.assertEqual(second["local_apply"]["status"], "unchanged")
        changed = copy.deepcopy(self.request)
        changed["table"]["columns"].append({"name": "new_column", "type": "STRING"})
        with self.assertRaisesRegex(PlanningError, "differs"):
            apply_local(changed, self.policy, self.state, "bob")
        with closing(sqlite3.connect(first["local_apply"]["database"])) as connection, connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM monitoring_table_metadata").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0], 3)
            connection.execute("DELETE FROM simulated_grants WHERE principal='lending_analysts'")
        with self.assertRaisesRegex(PlanningError, "differs"):
            apply_local(self.request, self.policy, self.state, "bob")

    def test_failed_monitoring_write_rolls_back_table_and_grants(self):
        first = apply_local(self.request, self.policy, self.state, "alice")
        with closing(sqlite3.connect(first["local_apply"]["database"])) as connection, connection:
            connection.execute(
                "CREATE TRIGGER reject_metadata BEFORE INSERT ON monitoring_table_metadata "
                "BEGIN SELECT RAISE(ABORT, 'metadata unavailable'); END"
            )
        another = copy.deepcopy(self.request)
        another["table"]["name"] = "other_applications"
        with self.assertRaisesRegex(PlanningError, "metadata unavailable"):
            apply_local(another, self.policy, self.state, "alice")
        with closing(sqlite3.connect(first["local_apply"]["database"])) as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM simulated_tables WHERE table_name='other_applications'"
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name='data__regulated_prod__lending__other_applications'"
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0], 3)

    def test_policy_failure_does_not_create_state_and_products_are_separate(self):
        invalid = copy.deepcopy(self.request)
        invalid["table"]["access"]["readers"] = ["consumer_analysts"]
        with self.assertRaises(PlanningError):
            apply_local(invalid, self.policy, self.state, "alice")
        self.assertEqual(list(self.state.iterdir()), [])
        regulated = apply_local(self.request, self.policy, self.state, "alice")
        consumer = load_yaml(ROOT / "examples" / "consumer_table.yaml")
        inventory = load_yaml(ROOT / "examples" / "legacy_inventory.yaml")
        legacy = apply_local(consumer, self.policy, self.state, "bob", inventory)
        self.assertNotEqual(regulated["local_apply"]["database"], legacy["local_apply"]["database"])
        self.assertEqual(legacy["legacy_inventory_report"]["tables"][1]["status"], "non_compliant")
        self.assertFalse(check_access(regulated, self.state, "consumer_analysts", "read"))

    def test_metadata_labels_and_missing_state_are_validated(self):
        self.request["table"]["metrics"] = {"untrusted": {"nested": "value"}}
        with self.assertRaisesRegex(PlanningError, "must be a non-empty string"):
            apply_local(self.request, self.policy, self.state, "alice")
        self.request["table"]["metrics"] = {}
        plan = create_run_plan(self.request, self.policy)
        with self.assertRaisesRegex(PlanningError, "local access check failed"):
            check_access(plan, self.state, "lending_analysts", "read")
        self.assertEqual(list(self.state.iterdir()), [])

    def test_cli_apply_and_check_access(self):
        command = [
            sys.executable, "-m", "lakehouse_planner", str(ROOT / "examples" / "financial_transactions.yaml"),
            "--policy", str(ROOT / "policies.yaml"), "--state-dir", str(self.state),
        ]
        result = subprocess.run(command + ["--apply-local", "--actor", "alice"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["local_apply"]["status"], "created")
        result = subprocess.run(command + ["--show-monitoring"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["metadata"]["created_by"], "alice")
        result = subprocess.run(
            command + ["--read-local", "lending_analysts"], cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rows"], [])
        result = subprocess.run(
            command + ["--read-local", "consumer_analysts"], cwd=ROOT, capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("simulated read denied", result.stderr)
        result = subprocess.run(
            command + ["--check-access", "lending_analysts", "--action", "read"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["allowed"])
        result = subprocess.run(
            command + ["--check-access", "consumer_analysts", "--action", "read"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 3)
        self.assertFalse(json.loads(result.stdout)["allowed"])


if __name__ == "__main__":
    unittest.main()
