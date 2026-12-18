"""Local development UI for Wayfarer. Offline only: scripted stub model, mock supplier, in-memory memory.

    .venv/bin/python ui/dev_server.py            # then open http://127.0.0.1:8765

Security (local dev):
- Binds to 127.0.0.1 only and refuses any other bind address.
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

HOST = "127.0.0.1"
PORT = int(os.environ.get("WAYFARER_UI_PORT", "8765"))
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
        return self.headers.get("Host", "") in {f"{HOST}:{PORT}", f"localhost:{PORT}"}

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
            result = _entry.handle(payload, {USER_HEADER: actor}, derive_runtime_session_id(actor, session))
            result["activity"] = _activity[start:]
        return self._json(int(result.get("status", 200)), result)


def main() -> None:
    if HOST != "127.0.0.1":  # pragma: no cover
        raise SystemExit("This dev server only binds to 127.0.0.1.")
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Wayfarer local UI (offline, stub model): http://{HOST}:{PORT}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
