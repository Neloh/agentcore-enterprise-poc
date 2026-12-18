"""Local development UI for Wayfarer. Offline only: scripted stub model, mock supplier, in-memory memory.

    .venv/bin/python ui/dev_server.py            # then open http://127.0.0.1:8765

Security (local dev):
- Binds to 127.0.0.1. The only other allowed bind is 0.0.0.0 inside the kind cluster pod, and only when
  WAYFARER_UI_IN_CLUSTER=true is set. There the Service is ClusterIP, nothing is published, and the
  browser reaches it through `kubectl port-forward --address 127.0.0.1`.
- Rejects requests whose Host header is not this loopback address (blocks DNS rebinding).
- POST endpoints require Content-Type: application/json, so another website cannot submit a form to them.
- The "sign in as" picker is a local stand-in for Cognito. It exists only in this dev server.
  In AWS the identity comes from the verified token (services/adapter).
- The sandbox "pay" button simulates the payment provider's webhook. It does not exist in AWS.
"""

from __future__ import annotations

import json
import os
import sys
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "wayfarer"))

from wayfarer.agents import Deps  # noqa: E402
from wayfarer.entrypoint import USER_HEADER, Entrypoint, derive_runtime_session_id  # noqa: E402
from wayfarer.knowledge import KnowledgeGraph  # noqa: E402
from wayfarer.memory import InMemoryMemoryStore  # noqa: E402
from wayfarer.suppliers import MockSupplier  # noqa: E402
from wayfarer.workspace import Workspace  # noqa: E402

import telemetry  # noqa: E402  (ui/telemetry.py)

HOST = os.environ.get("WAYFARER_UI_BIND", "127.0.0.1")
PORT = int(os.environ.get("WAYFARER_UI_PORT", "8765"))
IN_CLUSTER = os.environ.get("WAYFARER_UI_IN_CLUSTER") == "true"
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
STATIC = Path(__file__).resolve().parent / "static"
USERS = {"alice": "Alice (test user)", "bob": "Bob (test user)"}
MAX_BODY = 16384

_lock = threading.Lock()  # the stub stack is not built for concurrent turns
_activity: list[dict] = []
_deps = Deps(
    memory=InMemoryMemoryStore(),
    workspace=Workspace(Path(tempfile.mkdtemp(prefix="wayfarer-ui-"))),
    supplier=MockSupplier(),
    knowledge=KnowledgeGraph.load(ROOT / "knowledge"),
    activity=_activity,
)
_entry = Entrypoint(_deps)


class Handler(BaseHTTPRequestHandler):
    server_version = "wayfarer-dev"

    def log_message(self, fmt, *args):  # keep message text out of the console log
        sys.stderr.write(f"{self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''}\n")

    def _host_ok(self) -> bool:
        # The browser always reaches this through a loopback address (directly, or via kubectl
        # port-forward), so accept only loopback names whatever the bind address is.
        return self.headers.get("Host", "") in ALLOWED_HOSTS

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"error": "bad host"})
        path = self.path.split("?")[0]
        files = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css")}
        if path in files:
            name, ctype = files[path]
            return self._send(200, (STATIC / name).read_bytes(), ctype)
        if path == "/api/users":
            return self._json(200, USERS)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._host_ok():
            return self._json(403, {"error": "bad host"})
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self._json(415, {"error": "use application/json"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._json(413, {"error": "too large"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad json"})
        actor = body.get("user")
        if actor not in USERS:
            return self._json(400, {"error": "pick a test user"})
        session = str(body.get("session_id") or "web")
        path = self.path.split("?")[0]

        with _lock:
            start = len(_activity)
            if path == "/api/chat":
                payload = {"actor_id": actor, "session_id": session, "message": body.get("message", ""), "correlation_id": "loc-" + secrets.token_hex(4)}
            elif path == "/api/memory":
                payload = {"actor_id": actor, "session_id": session, "op": "memory_list"}
            elif path == "/api/forget":
                payload = {"actor_id": actor, "session_id": session, "op": "memory_forget"}
            elif path == "/api/dev/pay":
                paid = [cid for cid, c in _deps.supplier._checkouts.items() if c["actor"] == actor and c["status"] == "PENDING"]
                for cid in paid:
                    _deps.supplier.mark_paid(cid)
                return self._json(200, {"paid": paid})
            elif path == "/api/notes":
                try:
                    return self._json(200, {"notes": _deps.workspace.read_notes(session)})
                except ValueError:
                    return self._json(400, {"error": "bad session"})
            else:
                return self._json(404, {"error": "not found"})
            with telemetry.request_span(path, payload["correlation_id"] if "correlation_id" in payload else "") as span:
                result = _entry.handle(payload, {USER_HEADER: actor}, derive_runtime_session_id(actor, session))
                result["activity"] = _activity[start:]
                status = int(result.get("status", 200))
                telemetry.record(span, path, status, result["activity"])
        return self._json(status, result)


def check_bind(host: str, in_cluster: bool) -> None:
    if host == "127.0.0.1":
        return
    if host == "0.0.0.0" and in_cluster:
        return
    raise SystemExit("Binds to 127.0.0.1 only. 0.0.0.0 is allowed only in the cluster pod (WAYFARER_UI_IN_CLUSTER=true).")


def main() -> None:
    check_bind(HOST, IN_CLUSTER)
    telemetry.setup()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Wayfarer local UI (offline, stub model): http://{HOST}:{PORT}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
