import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from lakehouse_planner.planner import PlanningError, assess_legacy_inventory, create_plan, load_yaml


ROOT = Path(__file__).resolve().parents[1]


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.request = load_yaml(ROOT / "examples" / "financial_transactions.yaml")
        self.policy = load_yaml(ROOT / "policies.yaml")

    def test_example_produces_derived_configuration_and_managed_delta_sql(self):
        plan = create_plan(self.request, self.policy)
        self.assertEqual(
            plan["target"],
            {"catalog": "regulated_prod", "schema": "lending", "table": "loan_applications"},
        )
        self.assertEqual(plan["derived_configuration"], {
            "workspace": "regulated_production_workspace",
            "table_format": "delta",
            "table_type": "managed",
            "storage": "catalog_managed",
            "technical_owner": "platform_provisioning_group",
            "business_owner": "lending_engineering",
            "cost_center": "CC1001",
            "audit_profile": "regulated",
            "execution_identity": "regulated_provisioning_sp",
        })
        self.assertEqual(plan["requested_access"], {
            "readers": ["lending_analysts"], "writers": ["lending_pipeline_sp"],
        })
        self.assertEqual(
            [column["classification"] for column in plan["columns"]],
            ["restricted", "confidential", "restricted", "restricted"],
        )
        catalog, schema, table = plan["statements"]
        self.assertEqual(catalog, "CREATE CATALOG IF NOT EXISTS `regulated_prod`;")
        self.assertEqual(schema, "CREATE SCHEMA IF NOT EXISTS `regulated_prod`.`lending`;")
        self.assertIn("CREATE TABLE IF NOT EXISTS `regulated_prod`.`lending`.`loan_applications`", table)
        self.assertIn("`annual_income` DECIMAL(18,2)", table)
        self.assertIn("`application_id` STRING NOT NULL", table)
        self.assertIn("'meridian.cost_center' = 'CC1001'", table)
        self.assertIn("USING DELTA", table)
        self.assertNotIn("LOCATION", table)

    def test_policy_rejects_unapproved_request_values(self):
        for field, value in (
            ("product", "unknown"),
            ("domain", "analytics"),
            ("environment", "dev"),
            ("owner", "consumer_data"),
            ("cost_center", "CC2001"),
            ("classification", "internal"),
            ("access", {"readers": ["consumer_analysts"], "writers": []}),
            ("access", {"readers": [], "writers": ["consumer_pipeline_sp"]}),
        ):
            with self.subTest(field=field, value=value):
                request = copy.deepcopy(self.request)
                request["table"][field] = value
                with self.assertRaises(PlanningError):
                    create_plan(request, self.policy)

    def test_policy_cannot_reuse_catalog_across_products(self):
        self.policy["products"]["consumer"]["environments"]["prod"]["catalog"] = "regulated_prod"
        with self.assertRaisesRegex(PlanningError, "reused"):
            create_plan(self.request, self.policy)

    def test_rejects_unsafe_or_invalid_request(self):
        cases = [
            ("name", "loan; DROP TABLE x"),
            ("columns", []),
            ("columns", [{"name": "id", "type": "STRING); DROP TABLE x"}]),
            ("columns", [{"name": "id", "type": "DECIMAL(39,2)"}]),
            ("columns", [{"name": "id", "type": "DECIMAL(2,3)"}]),
            ("columns", [{"name": "id", "type": "INT", "nullable": "false"}]),
            ("columns", [{"name": "id", "type": "INT"}, {"name": "id", "type": "STRING"}]),
            ("storage", "s3://unapproved"),
            ("execution_identity", "privileged_sp"),
            ("description", ""),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                request = copy.deepcopy(self.request)
                request["table"][field] = value
                with self.assertRaises(PlanningError):
                    create_plan(request, self.policy)

    def test_rejects_column_more_sensitive_than_table(self):
        self.policy["products"]["regulated"]["domains"]["lending"]["access"]["confidential"] = {
            "readers": ["lending_analysts"], "writers": ["lending_pipeline_sp"],
        }
        self.request["table"]["classification"] = "confidential"
        with self.assertRaisesRegex(PlanningError, "cannot exceed"):
            create_plan(self.request, self.policy)

    def test_empty_access_is_allowed_but_duplicate_principals_are_not(self):
        self.request["table"]["access"] = {"readers": [], "writers": []}
        self.assertEqual(create_plan(self.request, self.policy)["requested_access"], {
            "readers": [], "writers": [],
        })
        self.request["table"]["access"]["readers"] = ["lending_analysts", "lending_analysts"]
        with self.assertRaisesRegex(PlanningError, "duplicates"):
            create_plan(self.request, self.policy)

    def test_duplicate_yaml_keys_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.yaml"
            path.write_text("table: one\ntable: two\n", encoding="utf-8")
            with self.assertRaisesRegex(PlanningError, "duplicate YAML key"):
                load_yaml(path)

    def test_cli_returns_plan_and_rejects_invalid_request_without_output(self):
        command = [
            sys.executable, "-m", "lakehouse_planner",
            str(ROOT / "examples" / "financial_transactions.yaml"),
            "--policy", str(ROOT / "policies.yaml"),
        ]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["mode"], "plan_only")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.yaml"
            path.write_text("api_version: v2\ntable: {}\n", encoding="utf-8")
            command[3] = str(path)
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("api_version must be v1", result.stderr)

    def test_inventory_reports_findings_and_unknowns_for_each_table(self):
        inventory = load_yaml(ROOT / "examples" / "legacy_inventory.yaml")
        report = assess_legacy_inventory(inventory, self.policy, "consumer", "prod")
        self.assertEqual(report["coverage"], "unverified")
        self.assertEqual(report["tables_checked"], 3)
        good, bad, unknown = report["tables"]
        self.assertEqual(good["status"], "no_issues_in_checked_fields")
        self.assertEqual(bad["status"], "non_compliant")
        self.assertEqual(
            {finding["code"] for finding in bad["findings"]},
            {"missing_owner", "missing_cost_center", "unapproved_access"},
        )
        self.assertTrue(all(finding["remediation"] for finding in bad["findings"]))
        self.assertEqual(unknown["status"], "unknown")
        self.assertEqual(unknown["findings"][0]["code"], "access_unavailable")

    def test_inventory_flags_policy_mismatches_and_unknown_domain(self):
        inventory = load_yaml(ROOT / "examples" / "legacy_inventory.yaml")
        table = inventory["tables"][0]
        table["cost_center"] = "CC9999"
        table["classification"] = "restricted"
        table["access"]["writers"] = ["other_writer"]
        report = assess_legacy_inventory(inventory, self.policy, "consumer", "prod")
        self.assertEqual(
            {finding["code"] for finding in report["tables"][0]["findings"]},
            {"unapproved_cost_center", "unapproved_classification", "access_unverified"},
        )
        table["schema"] = "unknown"
        report = assess_legacy_inventory(inventory, self.policy, "consumer", "prod")
        self.assertEqual(
            {finding["code"] for finding in report["tables"][0]["findings"]},
            {"unapproved_domain", "domain_controls_unverified"},
        )

    def test_inventory_rejects_incorrect_scope_or_malformed_input(self):
        inventory = load_yaml(ROOT / "examples" / "legacy_inventory.yaml")
        with self.assertRaisesRegex(PlanningError, "requires a configured legacy product"):
            assess_legacy_inventory(inventory, self.policy, "regulated", "prod")
        wrong_catalog = copy.deepcopy(inventory)
        wrong_catalog["catalog"] = "regulated_prod"
        with self.assertRaisesRegex(PlanningError, "inventory catalog"):
            assess_legacy_inventory(wrong_catalog, self.policy, "consumer", "prod")
        duplicate = copy.deepcopy(inventory)
        duplicate["tables"].append(copy.deepcopy(duplicate["tables"][0]))
        with self.assertRaisesRegex(PlanningError, "duplicate inventory table"):
            assess_legacy_inventory(duplicate, self.policy, "consumer", "prod")
        invalid = copy.deepcopy(inventory)
        invalid["tables"][0]["access"] = {"readers": [], "writers": None}
        with self.assertRaisesRegex(PlanningError, "must be a list"):
            assess_legacy_inventory(invalid, self.policy, "consumer", "prod")

    def test_legacy_cli_requires_snapshot_and_reports_without_blocking(self):
        command = [
            sys.executable, "-m", "lakehouse_planner",
            str(ROOT / "examples" / "consumer_table.yaml"),
            "--policy", str(ROOT / "policies.yaml"),
        ]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("--legacy-inventory is required", result.stderr)

        command.extend(["--legacy-inventory", str(ROOT / "examples" / "legacy_inventory.yaml")])
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["request_policy"]["status"], "passed")
        self.assertEqual(plan["request_policy"]["execution"], "not_available")
        self.assertEqual(plan["legacy_inventory_report"]["tables"][1]["status"], "non_compliant")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.yaml"
            request = load_yaml(ROOT / "examples" / "consumer_table.yaml")
            request["table"]["cost_center"] = "CC9999"
            path.write_text(yaml.safe_dump(request), encoding="utf-8")
            command[3] = str(path)
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("Planning failed:", result.stderr)


if __name__ == "__main__":
    unittest.main()
