"""Loopback-only analyst form for the local simulator."""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .planner import PlanningError, _validate_policy, create_plan, load_yaml
from .simulator import apply_local

LOGGER = logging.getLogger(__name__)
ASSETS = Path(__file__).parent / "web"
MAX_BODY = 64 * 1024


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


class FormServer(ThreadingHTTPServer):
    def __init__(self, port: int, policy: dict, state_dir: Path, legacy_inventory: Path | None):
        validated_policy = _validate_policy(policy)
        super().__init__(("127.0.0.1", port), FormHandler)
        self.policy = validated_policy
        self.state_dir = state_dir
        self.legacy_inventory = legacy_inventory
        self.csrf_token = secrets.token_urlsafe(32)

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class FormHandler(BaseHTTPRequestHandler):
    server: FormServer

    def _respond(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: dict) -> None:
        self._respond(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _host_allowed(self) -> bool:
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self) -> None:
        if not self._host_allowed():
            self._json(403, {"error": "Invalid host."})
            return
        path = urlsplit(self.path).path
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/form.js": ("form.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
        }
        if path == "/api/options":
            self._json(200, {
                "products": self.server.policy["products"],
                "token": self.server.csrf_token,
                "legacy_inventory_configured": self.server.legacy_inventory is not None,
            })
        elif path in assets:
            name, content_type = assets[path]
            try:
                body = (ASSETS / name).read_bytes()
            except OSError:
                LOGGER.exception("Unable to read form asset %s", name)
                self._json(500, {"error": "The local form could not be loaded. See server logs."})
                return
            self._respond(200, body, content_type)
        else:
            self._json(404, {"error": "Not found."})

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", ""))
            if length <= 0 or length > MAX_BODY:
                raise ValueError("Request size is invalid.")
            self.connection.settimeout(5)
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Request body is incomplete.")
        except (ValueError, OSError) as exc:
            self._json(400, {"error": str(exc)})
            return
        if not self._host_allowed() or self.headers.get("Origin") != self.server.origin:
            self._json(403, {"error": "Request origin is not allowed."})
            return
        token = self.headers.get("X-Form-Token", "")
        if not hmac.compare_digest(token, self.server.csrf_token):
            self._json(403, {"error": "Form session expired. Reload the page and try again."})
            return
        if urlsplit(self.path).path != "/api/submit":
            self._json(404, {"error": "Not found."})
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Request must be JSON."})
            return
        try:
            payload = json.loads(body, object_pairs_hook=_unique_pairs)
            if not isinstance(payload, dict) or set(payload) != {"actor", "table"}:
                raise ValueError("Request must contain an actor and table.")
            request = {"api_version": "v1", "table": payload["table"]}
            plan = create_plan(request, self.server.policy)
            inventory = None
            if plan["metadata"]["boundary"] == "legacy":
                if self.server.legacy_inventory is None:
                    raise PlanningError(
                        "A legacy inventory is not configured. Ask the platform team to start "
                        "the form with a legacy inventory snapshot."
                    )
                inventory = load_yaml(self.server.legacy_inventory)
            result = apply_local(request, self.server.policy, self.server.state_dir, payload["actor"], inventory)
        except (ValueError, UnicodeError) as exc:
            self._json(400, {"error": str(exc)})
            return
        self._json(200, {
            "status": result["local_apply"]["status"],
            "target": result["target"],
            "monitoring_catalog": result["local_apply"]["monitoring_catalog"],
            "legacy_inventory_report": result.get("legacy_inventory_report"),
        })


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the analyst form for local simulation only.")
    parser.add_argument("--port", type=int, default=8765, help="loopback port (default: 8765)")
    parser.add_argument("--policy", type=Path, default=Path("policies.yaml"))
    parser.add_argument("--state-dir", type=Path, default=Path(".lakehouse-state"))
    parser.add_argument("--legacy-inventory", type=Path, help="server-managed legacy snapshot")
    args = parser.parse_args()
    try:
        policy = load_yaml(args.policy)
        if args.legacy_inventory is not None:
            load_yaml(args.legacy_inventory)
        with FormServer(args.port, policy, args.state_dir, args.legacy_inventory) as server:
            print(f"Local simulator form: {server.origin}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nForm stopped.")
    except (PlanningError, OSError, OverflowError) as exc:
        parser.exit(1, f"Could not start local form: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
