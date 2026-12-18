"""The local UI server must stay loopback-only and reject cross-site requests."""

import http.client
import importlib
import json
import socket
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ui"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    port = _free_port()
    mp = pytest.MonkeyPatch()
    mp.setenv("WAYFARER_UI_PORT", str(port))
    sys.modules.pop("dev_server", None)
    ds = importlib.import_module("dev_server")
    httpd = ds.ThreadingHTTPServer((ds.HOST, port), ds.Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield ds, port
    httpd.shutdown()
    mp.undo()


def req(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read()


def test_binds_loopback_only(server):
    ds, _ = server
    assert ds.HOST == "127.0.0.1"


def test_page_served_with_security_headers(server):
    _, port = server
    status, headers, body = req(port, "GET", "/")
    assert status == 200 and b"Wayfarer" in body
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_wrong_host_header_rejected(server):
    _, port = server
    assert req(port, "GET", "/", headers={"Host": "attacker.example"})[0] == 403


def test_form_post_rejected(server):
    _, port = server
    status, _, _ = req(port, "POST", "/api/chat", body="user=alice&message=hi",
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert status == 415


def test_unknown_user_rejected_and_chat_works(server):
    _, port = server
    h = {"Content-Type": "application/json"}
    assert req(port, "POST", "/api/chat", json.dumps({"user": "mallory", "message": "hi"}), h)[0] == 400
    status, _, body = req(port, "POST", "/api/chat", json.dumps({"user": "alice", "message": "find flights from Durban to Mauritius"}), h)
    data = json.loads(body)
    assert status == 200 and "F-101" in data["reply"]
    assert [a["tool"] for a in data["activity"]] == ["search_agent", "search_flights"]


def test_ui_never_uses_innerhtml():
    js = (Path(__file__).resolve().parents[1] / "ui" / "static" / "app.js").read_text()
    assert "innerHTML" not in js.replace("never innerHTML", "")


def test_bind_guard(server):
    ds, _ = server
    ds.check_bind("127.0.0.1", False)
    ds.check_bind("0.0.0.0", True)
    for host, flag in (("0.0.0.0", False), ("192.168.1.5", True), ("::", True)):
        with pytest.raises(SystemExit):
            ds.check_bind(host, flag)


def test_host_check_does_not_depend_on_bind_address(server):
    ds, port = server
    assert ds.ALLOWED_HOSTS == {f"127.0.0.1:{port}", f"localhost:{port}"}
    assert f"0.0.0.0:{port}" not in ds.ALLOWED_HOSTS
