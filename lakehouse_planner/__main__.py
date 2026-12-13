"""Plan or simulate a table request."""

import argparse
import json
import sys
from pathlib import Path

from .planner import PlanningError, create_run_plan, load_yaml
from .simulator import apply_local, check_access, monitoring_record, read_local


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate a Databricks plan or run a local SQLite simulation; no Databricks SQL is executed."
    )
    parser.add_argument("request", type=Path, help="YAML table request")
    parser.add_argument(
        "--policy", type=Path, default=Path("policies.yaml"),
        help="trusted policy YAML (default: policies.yaml in the current directory)",
    )
    parser.add_argument(
        "--legacy-inventory", type=Path,
        help="local legacy catalog snapshot (required for legacy requests)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply-local", action="store_true", help="create the table in a local simulator")
    mode.add_argument("--check-access", metavar="PRINCIPAL", help="simulate an access check for a principal")
    mode.add_argument("--read-local", metavar="PRINCIPAL", help="read through simulated access controls")
    mode.add_argument("--show-monitoring", action="store_true", help="show local monitoring metadata and events")
    parser.add_argument("--actor", help="simulated creator identity, required with --apply-local")
    parser.add_argument("--action", choices=("read", "write"), help="action to test with --check-access")
    parser.add_argument("--state-dir", type=Path, default=Path(".lakehouse-state"), help="local simulator directory")
    args = parser.parse_args()
    if args.apply_local and not args.actor:
        parser.error("--actor is required with --apply-local")
    if args.actor and not args.apply_local:
        parser.error("--actor requires --apply-local")
    if bool(args.check_access) != bool(args.action):
        parser.error("--check-access and --action must be used together")
    try:
        policy = load_yaml(args.policy)
        request = load_yaml(args.request)
        inventory = load_yaml(args.legacy_inventory) if args.legacy_inventory else None
        if args.apply_local:
            plan = apply_local(request, policy, args.state_dir, args.actor, inventory)
        else:
            plan = create_run_plan(request, policy, inventory)
        if args.show_monitoring:
            print(json.dumps(monitoring_record(plan, args.state_dir), indent=2))
            return 0
        if args.read_local:
            rows = read_local(plan, args.state_dir, args.read_local)
            print(json.dumps({
                "mode": "local_simulation", "target": plan["target"], "principal": args.read_local,
                "principal_verified": False, "rows": rows,
            }, indent=2))
            return 0
        if args.check_access:
            allowed = check_access(plan, args.state_dir, args.check_access, args.action)
            print(json.dumps({
                "mode": "local_simulation", "target": plan["target"], "principal": args.check_access,
                "action": args.action, "allowed": allowed, "principal_verified": False,
            }, indent=2))
            return 0 if allowed else 3
    except PlanningError as exc:
        print(f"Planning failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
