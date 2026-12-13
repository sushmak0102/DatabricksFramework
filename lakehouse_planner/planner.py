"""Validate table requests and generate a plan without connecting to Databricks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml


class PlanningError(ValueError):
    """A request or policy cannot be safely planned."""


class UniqueKeyLoader(yaml.SafeLoader):
    """Reject duplicate keys rather than silently accepting the last value."""


def _construct_mapping(loader: UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str):
            raise PlanningError("YAML mapping keys must be strings")
        if key in mapping:
            raise PlanningError(f"duplicate YAML key: {key}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)

IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,127}\Z")
COST_CENTER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
DECIMAL = re.compile(r"DECIMAL\(([0-9]{1,2}),\s*([0-9]{1,2})\)\Z")
CLASSIFICATIONS = ("internal", "confidential", "restricted")
SIMPLE_TYPES = {
    "STRING", "BOOLEAN", "TINYINT", "SMALLINT", "INT", "BIGINT",
    "FLOAT", "DOUBLE", "DATE", "TIMESTAMP", "BINARY",
}


def load_yaml(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as source:
            return yaml.load(source, Loader=UniqueKeyLoader)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise PlanningError(f"cannot read YAML from {path}: {exc}") from exc


def _object(value: Any, label: str, required: set[str], optional: set[str] | None = None) -> dict:
    if not isinstance(value, dict):
        raise PlanningError(f"{label} must be a mapping")
    missing = required - value.keys()
    extra = value.keys() - required - (optional or set())
    if missing:
        raise PlanningError(f"{label} is missing: {', '.join(sorted(missing))}")
    if extra:
        raise PlanningError(f"{label} has unknown fields: {', '.join(sorted(extra))}")
    return value


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise PlanningError(
            f"{label} must be a lowercase identifier, starting with a letter "
            "and containing only letters, digits or underscores (max 128 characters)"
        )
    return value


def _identifier_list(value: Any, label: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not value and not allow_empty):
        raise PlanningError(f"{label} must be a {'list' if allow_empty else 'non-empty list'}")
    result = [_identifier(item, label) for item in value]
    if len(set(result)) != len(result):
        raise PlanningError(f"{label} contains duplicates")
    return result


def _type(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise PlanningError(f"{label} must be a supported SQL type")
    normalized = value.strip().upper()
    if normalized in SIMPLE_TYPES:
        return normalized
    match = DECIMAL.fullmatch(normalized)
    if match:
        precision, scale = map(int, match.groups())
        if not 1 <= precision <= 38:
            raise PlanningError(f"{label} decimal total digits must be between 1 and 38")
        if scale > precision:
            raise PlanningError(f"{label} decimal places cannot exceed total digits")
        return f"DECIMAL({precision},{scale})"
    raise PlanningError(f"{label} is not a supported SQL type: {value!r}")


def _mapping(value: Any, label: str) -> dict:
    if not isinstance(value, dict) or not value:
        raise PlanningError(f"{label} must be a non-empty mapping")
    return value


def _cost_center(value: Any, label: str) -> str:
    if not isinstance(value, str) or not COST_CENTER.fullmatch(value):
        raise PlanningError(f"{label} must be an alphanumeric cost center (hyphens and underscores allowed)")
    return value


def _classification(value: Any, label: str) -> str:
    if not isinstance(value, str) or value not in CLASSIFICATIONS:
        raise PlanningError(f"{label} must be one of: {', '.join(CLASSIFICATIONS)}")
    return value


def _validate_policy(policy: Any) -> dict:
    policy = _object(policy, "policy", {"products"})
    products = _mapping(policy["products"], "policy.products")
    catalogs = {}
    for product_name, product in products.items():
        _identifier(product_name, "policy product")
        product = _object(product, f"policy product {product_name}", {"boundary", "environments", "domains"})
        if product["boundary"] not in ("legacy", "regulated"):
            raise PlanningError(f"policy {product_name}.boundary must be legacy or regulated")
        environments = _mapping(product["environments"], f"policy {product_name}.environments")
        for environment, settings in environments.items():
            _identifier(environment, "policy environment")
            label = f"policy {product_name}.{environment}"
            settings = _object(settings, label, {"workspace", "catalog", "technical_owner", "execution_identity", "audit_profile"})
            for key in ("workspace", "catalog", "technical_owner", "execution_identity", "audit_profile"):
                _identifier(settings[key], f"{label}.{key}")
            catalog = settings["catalog"]
            if catalog in catalogs:
                raise PlanningError(f"catalog {catalog!r} is reused by multiple product/environment pairs")
            catalogs[catalog] = (product_name, environment)

        domains = _mapping(product["domains"], f"policy {product_name}.domains")
        for domain_name, domain in domains.items():
            _identifier(domain_name, "policy domain")
            label = f"policy {product_name}.{domain_name}"
            domain = _object(domain, label, {"owners", "access"})
            owners = _mapping(domain["owners"], f"{label}.owners")
            for owner, cost_centers in owners.items():
                _identifier(owner, f"{label} owner")
                if not isinstance(cost_centers, list) or not cost_centers:
                    raise PlanningError(f"{label}.{owner} cost centers must be a non-empty list")
                for cost_center in cost_centers:
                    _cost_center(cost_center, f"{label}.{owner} cost center")
                if len(set(cost_centers)) != len(cost_centers):
                    raise PlanningError(f"{label}.{owner} contains duplicate cost centers")
            access = _mapping(domain["access"], f"{label}.access")
            for level, permissions in access.items():
                _classification(level, f"{label} access classification")
                permissions = _object(permissions, f"{label}.{level}", {"readers", "writers"})
                for role in ("readers", "writers"):
                    _identifier_list(permissions[role], f"{label}.{level}.{role}", allow_empty=True)
    return policy


def _policy_findings(domain_policy: dict, owner: str | None, cost_center: str | None,
                     classification: str | None, access: dict | None) -> list[dict]:
    findings = []

    def add(code: str, message: str, remediation: str, status: str = "non_compliant") -> None:
        findings.append({"code": code, "status": status, "message": message, "remediation": remediation})

    if not owner:
        add("missing_owner", "Business owner is missing.", "Assign an approved domain owner.")
    elif owner not in domain_policy["owners"]:
        add("unapproved_owner", f"Owner {owner!r} is not approved.", "Assign an approved domain owner.")
    if not cost_center:
        add("missing_cost_center", "Cost center is missing.", "Assign an approved cost center for the owner.")
    elif owner and owner in domain_policy["owners"] and cost_center not in domain_policy["owners"][owner]:
        add("unapproved_cost_center", f"Cost center {cost_center!r} is not approved for {owner!r}.",
            "Use an approved cost center for the owner.")
    elif not owner or owner not in domain_policy["owners"]:
        add("cost_center_unverified", "Cost center cannot be verified without an approved owner.",
            "Confirm the owner and its approved cost center.", "unknown")

    if not classification:
        add("missing_classification", "Table classification is missing.", "Classify the table using an approved level.")
    elif classification not in domain_policy["access"]:
        add("unapproved_classification", f"Classification {classification!r} is not approved.",
            "Use an approved classification or request a policy change.")

    if access is None:
        add("access_unavailable", "Reader and writer grants were not supplied.",
            "Collect the effective reader and writer grants.", "unknown")
    elif classification not in domain_policy["access"]:
        add("access_unverified", "Access cannot be verified without an approved classification.",
            "Resolve the classification and review access.", "unknown")
    else:
        allowed = domain_policy["access"][classification]
        for role in ("readers", "writers"):
            for principal in access[role]:
                if principal not in allowed[role]:
                    add("unapproved_access", f"{role} principal {principal!r} is not approved.",
                        f"Remove the unapproved {role} grant or request policy approval.")
    return findings


def assess_legacy_inventory(inventory: Any, policy: Any, product: str, environment: str) -> dict:
    """Assess supplied observations, not the live catalog or snapshot completeness."""
    policy = _validate_policy(policy)
    if product not in policy["products"] or policy["products"][product]["boundary"] != "legacy":
        raise PlanningError("legacy inventory assessment requires a configured legacy product")
    product_policy = policy["products"][product]
    if environment not in product_policy["environments"]:
        raise PlanningError(f"environment {environment!r} is not allowed for {product!r}")
    expected_catalog = product_policy["environments"][environment]["catalog"]
    inventory = _object(inventory, "inventory", {"catalog", "tables"})
    if inventory["catalog"] != expected_catalog:
        raise PlanningError(f"inventory catalog must be {expected_catalog!r}")
    if not isinstance(inventory["tables"], list):
        raise PlanningError("inventory.tables must be a list")
    results = []
    seen = set()
    for index, table in enumerate(inventory["tables"], 1):
        label = f"inventory table {index}"
        table = _object(table, label, {"schema", "name", "owner", "cost_center", "classification", "access"})
        # Observed names may not follow the naming restrictions for new requests.
        for field in ("schema", "name"):
            if not isinstance(table[field], str) or not table[field].strip():
                raise PlanningError(f"{label}.{field} must be a non-empty string")
        key = (table["schema"], table["name"])
        if key in seen:
            raise PlanningError(f"duplicate inventory table: {table['schema']}.{table['name']}")
        seen.add(key)
        for field in ("owner", "cost_center", "classification"):
            if table[field] is not None and not isinstance(table[field], str):
                raise PlanningError(f"{label}.{field} must be a string or null")
        access = table["access"]
        if access is not None:
            access = _object(access, f"{label}.access", {"readers", "writers"})
            for role in ("readers", "writers"):
                if not isinstance(access[role], list) or not all(
                    isinstance(item, str) and item.strip() for item in access[role]
                ):
                    raise PlanningError(f"{label}.access.{role} must be a list of non-empty strings")
        if table["schema"] not in product_policy["domains"]:
            findings = [{
                "code": "unapproved_domain", "status": "non_compliant",
                "message": f"Schema {table['schema']!r} is not an approved domain.",
                "remediation": "Assign the table to an approved domain or request a policy change.",
            }, {
                "code": "domain_controls_unverified", "status": "unknown",
                "message": "Ownership, classification and access could not be checked without an approved domain.",
                "remediation": "Resolve the domain and reassess the table.",
            }]
        else:
            findings = _policy_findings(
                product_policy["domains"][table["schema"]], table["owner"], table["cost_center"],
                table["classification"], access,
            )
        status = (
            "non_compliant" if any(item["status"] == "non_compliant" for item in findings)
            else "unknown" if findings else "no_issues_in_checked_fields"
        )
        results.append({
            "catalog": expected_catalog, "schema": table["schema"], "table": table["name"],
            "status": status, "findings": findings,
        })
    return {
        "source": "local_snapshot",
        "catalog": expected_catalog,
        "coverage": "unverified",
        "tables_checked": len(results),
        "tables": results,
        "not_checked": [
            "Inventory completeness and freshness", "Effective or inherited grants and group membership",
            "Column classifications and schema", "Storage isolation", "Audit configuration",
            "Actual costs and table data",
        ],
    }


def create_plan(request: Any, policy: Any) -> dict:
    """Return a plan; this function never checks or mutates a live catalog."""
    policy = _validate_policy(policy)
    request = _object(request, "request", {"api_version", "table"})
    if request["api_version"] != "v1":
        raise PlanningError("api_version must be v1")
    table_request = _object(
        request["table"], "table",
        {"name", "product", "domain", "environment", "owner", "cost_center",
         "classification", "description", "columns", "access"},
        {"metrics"},
    )
    table = _identifier(table_request["name"], "table.name")
    product = _identifier(table_request["product"], "table.product")
    domain = _identifier(table_request["domain"], "table.domain")
    environment = _identifier(table_request["environment"], "table.environment")
    owner = _identifier(table_request["owner"], "table.owner")
    cost_center = _cost_center(table_request["cost_center"], "table.cost_center")
    classification = _classification(table_request["classification"], "table.classification")
    description = table_request["description"]
    if not isinstance(description, str) or not description.strip():
        raise PlanningError("table.description must be a non-empty string")
    metrics = table_request.get("metrics", {})
    if not isinstance(metrics, dict) or len(metrics) > 20:
        raise PlanningError("table.metrics must be a mapping with at most 20 labels")
    for key, value in metrics.items():
        _identifier(key, "table.metrics label")
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise PlanningError(f"table.metrics.{key} must be a non-empty string of at most 256 characters")

    products = policy["products"]
    if product not in products:
        raise PlanningError(f"product {product!r} is not allowed by policy")
    product_policy = products[product]
    if environment not in product_policy["environments"]:
        raise PlanningError(f"environment {environment!r} is not allowed for {product!r}")
    if domain not in product_policy["domains"]:
        raise PlanningError(f"domain {domain!r} is not allowed for {product!r}")
    domain_policy = product_policy["domains"][domain]
    access = _object(table_request["access"], "table.access", {"readers", "writers"})
    requested_access = {}
    for role in ("readers", "writers"):
        requested_access[role] = _identifier_list(access[role], f"table.access.{role}", allow_empty=True)
    findings = _policy_findings(domain_policy, owner, cost_center, classification, requested_access)
    if findings:
        raise PlanningError("; ".join(item["message"] for item in findings))

    columns = table_request["columns"]
    if not isinstance(columns, list) or not columns:
        raise PlanningError("columns must be a non-empty list")
    definitions = []
    planned_columns = []
    seen = set()
    for index, column in enumerate(columns, 1):
        label = f"column {index}"
        column = _object(column, label, {"name", "type"}, {"nullable", "classification"})
        name = _identifier(column["name"], f"{label}.name")
        if name in seen:
            raise PlanningError(f"duplicate column: {name}")
        seen.add(name)
        sql_type = _type(column["type"], f"{label}.type")
        nullable = column.get("nullable", True)
        if not isinstance(nullable, bool):
            raise PlanningError(f"{label}.nullable must be true or false")
        column_classification = _classification(column.get("classification", classification), f"{label}.classification")
        if CLASSIFICATIONS.index(column_classification) > CLASSIFICATIONS.index(classification):
            raise PlanningError(f"{label}.classification cannot exceed the table classification")
        definitions.append(f"  `{name}` {sql_type}" + ("" if nullable else " NOT NULL"))
        planned_columns.append({
            "name": name, "type": sql_type, "nullable": nullable,
            "classification": column_classification,
        })

    settings = product_policy["environments"][environment]
    catalog = settings["catalog"]
    qualified = f"`{catalog}`.`{domain}`.`{table}`"
    column_sql = ",\n".join(definitions)
    return {
        "mode": "plan_only",
        "request_policy": {"status": "passed", "execution": "not_available"},
        "target": {"catalog": catalog, "schema": domain, "table": table},
        "derived_configuration": {
            "workspace": settings["workspace"],
            "table_format": "delta",
            "table_type": "managed",
            "storage": "catalog_managed",
            "technical_owner": settings["technical_owner"],
            "business_owner": owner,
            "cost_center": cost_center,
            "audit_profile": settings["audit_profile"],
            "execution_identity": settings["execution_identity"],
        },
        "metadata": {
            "product": product,
            "domain": domain,
            "environment": environment,
            "boundary": product_policy["boundary"],
            "classification": classification,
            "description": description,
            "metrics": metrics,
        },
        "columns": planned_columns,
        "requested_access": requested_access,
        "statements": [
            f"CREATE CATALOG IF NOT EXISTS `{catalog}`;",
            f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.`{domain}`;",
            (
                f"CREATE TABLE IF NOT EXISTS {qualified} (\n{column_sql}\n)"
                "\nUSING DELTA\n"
                "TBLPROPERTIES (\n"
                f"  'meridian.product' = '{product}',\n"
                f"  'meridian.owner' = '{owner}',\n"
                f"  'meridian.cost_center' = '{cost_center}',\n"
                f"  'meridian.classification' = '{classification}'\n"
                ");"
            ),
        ],
        "warnings": [
            "No live resources were inspected or changed.",
            "Existing objects are not checked for schema, ownership, location or policy drift.",
            "Workspace, storage, technical owner, execution identity and audit profile are desired settings, not verified or configured.",
            "Requested access is validated against example policy but no grants are generated or applied.",
            "Description and column classifications are plan metadata only, not persisted in the SQL.",
            "Access control, audit logging, storage isolation and cost allocation are not enforced by this plan.",
        ],
    }


def create_run_plan(request: Any, policy: Any, legacy_inventory: Any = None) -> dict:
    """Validate a request and attach a legacy report when one is required."""
    plan = create_plan(request, policy)
    if plan["metadata"]["boundary"] == "legacy":
        if legacy_inventory is None:
            raise PlanningError("--legacy-inventory is required for a legacy request")
        plan["legacy_inventory_report"] = assess_legacy_inventory(
            legacy_inventory, policy, plan["metadata"]["product"], plan["metadata"]["environment"],
        )
    elif legacy_inventory is not None:
        raise PlanningError("--legacy-inventory is only supported for legacy requests")
    return plan
