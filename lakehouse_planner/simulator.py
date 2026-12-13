"""Local SQLite simulation; not a Databricks executor or security boundary."""

from __future__ import annotations

import base64
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .planner import PlanningError, _identifier, create_run_plan


DDL = (
    """CREATE TABLE IF NOT EXISTS simulated_tables (
        catalog TEXT NOT NULL, schema_name TEXT NOT NULL, table_name TEXT NOT NULL,
        physical_name TEXT NOT NULL UNIQUE, definition_json TEXT NOT NULL,
        physical_sql TEXT NOT NULL, PRIMARY KEY (catalog, schema_name, table_name))""",
    """CREATE TABLE IF NOT EXISTS simulated_grants (
        catalog TEXT NOT NULL, schema_name TEXT NOT NULL, table_name TEXT NOT NULL,
        role TEXT NOT NULL, principal TEXT NOT NULL,
        PRIMARY KEY (catalog, schema_name, table_name, role, principal),
        FOREIGN KEY (catalog, schema_name, table_name)
            REFERENCES simulated_tables (catalog, schema_name, table_name))""",
    """CREATE TABLE IF NOT EXISTS monitoring_table_metadata (
        catalog TEXT NOT NULL, schema_name TEXT NOT NULL, table_name TEXT NOT NULL,
        monitoring_catalog TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
        purpose TEXT NOT NULL, business_owner TEXT NOT NULL, cost_center TEXT NOT NULL,
        classification TEXT NOT NULL, metrics_json TEXT NOT NULL, columns_json TEXT NOT NULL,
        PRIMARY KEY (catalog, schema_name, table_name),
        FOREIGN KEY (catalog, schema_name, table_name)
            REFERENCES simulated_tables (catalog, schema_name, table_name))""",
    """CREATE TABLE IF NOT EXISTS audit_events (
        event_id INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, actor TEXT NOT NULL,
        event_type TEXT NOT NULL, catalog TEXT NOT NULL, schema_name TEXT NOT NULL,
        table_name TEXT NOT NULL, details_json TEXT NOT NULL)""",
)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _database(state_dir: Path, product: str, environment: str) -> Path:
    _identifier(product, "product")
    _identifier(environment, "environment")
    return state_dir / f"{product}__{environment}.sqlite3"


def _definition(plan: dict) -> dict:
    return {
        "target": plan["target"],
        "metadata": plan["metadata"],
        "derived_configuration": plan["derived_configuration"],
        "columns": plan["columns"],
        "requested_access": {role: sorted(values) for role, values in plan["requested_access"].items()},
    }


def _physical_sql(plan: dict) -> tuple[str, str]:
    target = plan["target"]
    name = f"data__{target['catalog']}__{target['schema']}__{target['table']}"
    columns = []
    for column in plan["columns"]:
        sql_type = column["type"]
        if sql_type in ("TINYINT", "SMALLINT", "INT", "BIGINT", "BOOLEAN"):
            local_type = "INTEGER"
        elif sql_type in ("FLOAT", "DOUBLE"):
            local_type = "REAL"
        elif sql_type.startswith("DECIMAL("):
            local_type = "NUMERIC"
        elif sql_type == "BINARY":
            local_type = "BLOB"
        else:
            local_type = "TEXT"
        columns.append(f'"{column["name"]}" {local_type}' + ("" if column["nullable"] else " NOT NULL"))
    return name, f'CREATE TABLE "{name}" ({", ".join(columns)})'


def apply_local(request: Any, policy: Any, state_dir: Path, actor: str,
                legacy_inventory: Any = None) -> dict:
    """Atomically simulate creation, grants, metadata and audit events."""
    actor = _identifier(actor, "simulated actor")
    plan = create_run_plan(request, policy, legacy_inventory)
    target = plan["target"]
    key = (target["catalog"], target["schema"], target["table"])
    product = plan["metadata"]["product"]
    environment = plan["metadata"]["environment"]
    path = _database(state_dir, product, environment)
    monitor = f"monitoring_{product}_{environment}"
    physical_name, physical_sql = _physical_sql(plan)
    definition = _json(_definition(plan))
    expected_grants = {
        (role, principal) for role, principals in plan["requested_access"].items()
        for principal in principals
    }
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE")
            for statement in DDL:
                connection.execute(statement)
            existing = connection.execute(
                "SELECT physical_name, definition_json, physical_sql FROM simulated_tables "
                "WHERE catalog=? AND schema_name=? AND table_name=?", key,
            ).fetchone()
            if existing is not None:
                grants = set(connection.execute(
                    "SELECT role, principal FROM simulated_grants "
                    "WHERE catalog=? AND schema_name=? AND table_name=?", key,
                ).fetchall())
                actual_sql = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (physical_name,),
                ).fetchone()
                metadata = connection.execute(
                    "SELECT monitoring_catalog, purpose, business_owner, cost_center, classification, "
                    "metrics_json, columns_json FROM monitoring_table_metadata "
                    "WHERE catalog=? AND schema_name=? AND table_name=?", key,
                ).fetchone()
                expected_metadata = (
                    monitor, plan["metadata"]["description"], plan["derived_configuration"]["business_owner"],
                    plan["derived_configuration"]["cost_center"], plan["metadata"]["classification"],
                    _json(plan["metadata"]["metrics"]), _json(plan["columns"]),
                )
                if (existing != (physical_name, definition, physical_sql) or grants != expected_grants
                        or actual_sql != (physical_sql,) or metadata != expected_metadata):
                    raise PlanningError("existing table or monitoring state differs from the request; "
                                        "migration and drift reconciliation are not supported")
                status = "unchanged"
            else:
                now = datetime.now(timezone.utc).isoformat()
                connection.execute(physical_sql)
                connection.execute(
                    "INSERT INTO simulated_tables VALUES (?, ?, ?, ?, ?, ?)",
                    (*key, physical_name, definition, physical_sql),
                )
                connection.execute(
                    "INSERT INTO monitoring_table_metadata VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*key, monitor, actor, now, plan["metadata"]["description"],
                     plan["derived_configuration"]["business_owner"], plan["derived_configuration"]["cost_center"],
                     plan["metadata"]["classification"], _json(plan["metadata"]["metrics"]), _json(plan["columns"])),
                )
                connection.execute(
                    "INSERT INTO audit_events (occurred_at, actor, event_type, catalog, schema_name, table_name, details_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (now, actor, "table_created", *key, _json({"purpose": plan["metadata"]["description"]})),
                )
                for role, principal in sorted(expected_grants):
                    connection.execute("INSERT INTO simulated_grants VALUES (?, ?, ?, ?, ?)", (*key, role, principal))
                    connection.execute(
                        "INSERT INTO audit_events (occurred_at, actor, event_type, catalog, schema_name, table_name, details_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (now, actor, "grant_created", *key, _json({"role": role, "principal": principal})),
                    )
                status = "created"
    except (OSError, sqlite3.Error) as exc:
        raise PlanningError(f"local simulation failed: {exc}") from exc
    plan["local_apply"] = {
        "status": status, "database": str(path),
        "monitoring_catalog": monitor, "metadata_table": "monitoring_table_metadata",
        "actor": actor, "actor_verified": False,
    }
    return plan


def check_access(plan: dict, state_dir: Path, principal: str, action: str) -> bool:
    """Simulate a read/write authorization decision for the planned target."""
    principal = _identifier(principal, "simulated principal")
    if action not in ("read", "write"):
        raise PlanningError("action must be read or write")
    path = _database(state_dir, plan["metadata"]["product"], plan["metadata"]["environment"])
    key = (plan["target"]["catalog"], plan["target"]["schema"], plan["target"]["table"])
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            return _authorized(connection, key, principal, action)
    except (OSError, sqlite3.Error) as exc:
        raise PlanningError(f"local access check failed: {exc}") from exc


def _authorized(connection: sqlite3.Connection, key: tuple[str, str, str],
                principal: str, action: str) -> bool:
    exists = connection.execute(
        "SELECT 1 FROM simulated_tables WHERE catalog=? AND schema_name=? AND table_name=?", key,
    ).fetchone()
    if not exists:
        raise PlanningError("target does not exist in local simulation")
    role = "readers" if action == "read" else "writers"
    return connection.execute(
        "SELECT 1 FROM simulated_grants WHERE catalog=? AND schema_name=? AND table_name=? "
        "AND role=? AND principal=?", (*key, role, principal),
    ).fetchone() is not None


def read_local(plan: dict, state_dir: Path, principal: str) -> list[dict]:
    """Read through the simulated grant check, not through an authenticated identity."""
    principal = _identifier(principal, "simulated principal")
    path = _database(state_dir, plan["metadata"]["product"], plan["metadata"]["environment"])
    key = (plan["target"]["catalog"], plan["target"]["schema"], plan["target"]["table"])
    physical_name, _ = _physical_sql(plan)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.execute("BEGIN")
            if not _authorized(connection, key, principal, "read"):
                raise PlanningError(f"simulated read denied for {principal!r}")
            cursor = connection.execute(f'SELECT * FROM "{physical_name}"')
            names = [column[0] for column in cursor.description]
            return [
                {name: {"base64": base64.b64encode(value).decode("ascii")} if isinstance(value, bytes) else value
                 for name, value in zip(names, row)}
                for row in cursor.fetchall()
            ]
    except (OSError, sqlite3.Error) as exc:
        raise PlanningError(f"local read failed: {exc}") from exc


def monitoring_record(plan: dict, state_dir: Path) -> dict:
    """Return local monitoring metadata and events for the requested table."""
    path = _database(state_dir, plan["metadata"]["product"], plan["metadata"]["environment"])
    key = (plan["target"]["catalog"], plan["target"]["schema"], plan["target"]["table"])
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            metadata = connection.execute(
                "SELECT * FROM monitoring_table_metadata WHERE catalog=? AND schema_name=? AND table_name=?", key,
            ).fetchone()
            if metadata is None:
                raise PlanningError("target has no local monitoring record")
            record = dict(metadata)
            record["metrics"] = json.loads(record.pop("metrics_json"))
            record["columns"] = json.loads(record.pop("columns_json"))
            events = []
            for row in connection.execute(
                "SELECT occurred_at, actor, event_type, details_json FROM audit_events "
                "WHERE catalog=? AND schema_name=? AND table_name=? ORDER BY event_id", key,
            ):
                event = dict(row)
                event["details"] = json.loads(event.pop("details_json"))
                events.append(event)
            return {"metadata": record, "events": events, "identity_verified": False}
    except (OSError, sqlite3.Error) as exc:
        raise PlanningError(f"local monitoring read failed: {exc}") from exc
