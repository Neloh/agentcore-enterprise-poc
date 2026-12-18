import json
import logging

import boto3
import pytest
from moto import mock_aws

from adapter import handler as h
from adapter.config import Settings
from adapter.idempotency import IdempotencyStore
from adapter.runtime import RuntimeRejected, RuntimeThrottled, RuntimeTimeout, RuntimeUnavailable

TABLE = "idem"


class FakeRuntime:
    def __init__(self):
        self.calls = []
        self.script = []  # exceptions or strings, consumed per call

    def invoke(self, **kw):
        self.calls.append(kw)
        item = self.script.pop(0) if self.script else "hello from the agent"
        if isinstance(item, Exception):
            raise item
        return item


class Ctx:
    def __init__(self, ms=25000):
        self.ms = ms

    def get_remaining_time_in_millis(self):
        return self.ms


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        c = boto3.client("dynamodb", region_name="us-east-1")
        c.create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        runtime = FakeRuntime()
        sleeps = []
        h._deps = h.Deps(Settings(), IdempotencyStore(c, TABLE), runtime, sleep=sleeps.append)
        yield runtime, sleeps
        h._deps = None


def event(message="hi", key="key-12345678", actor="alice", session="s1", route=("POST", "/v1/chat"), body=None, **extra):
    headers = {"Idempotency-Key": key} if key else {}
    headers.update(extra.get("headers", {}))
    return {
        "httpMethod": route[0],
        "resource": route[1],
        "headers": headers,
        "body": json.dumps(body if body is not None else {"message": message, "session_id": session}),
        "requestContext": {"requestId": "req-1", "authorizer": {"claims": {"sub": actor}} if actor else {}},
    }


def body(r):
    return json.loads(r["body"])


def test_success_and_response_shape(env):
    runtime, _ = env
    r = h.lambda_handler(event(), Ctx())
    assert r["statusCode"] == 200 and body(r)["reply"] == "hello from the agent"
    assert r["headers"]["X-Correlation-Id"] == "req-1" and r["headers"]["Cache-Control"] == "no-store"
    assert len(runtime.calls) == 1


def test_retry_with_same_key_replays_without_calling_runtime_again(env):
    runtime, _ = env
    first = h.lambda_handler(event(), Ctx())
    second = h.lambda_handler(event(), Ctx())
    assert second["statusCode"] == 200 and second["body"] == first["body"]
    assert second["headers"]["Idempotent-Replayed"] == "true"
    assert len(runtime.calls) == 1


def test_same_key_different_body_is_422(env):
    h.lambda_handler(event("one"), Ctx())
    r = h.lambda_handler(event("two"), Ctx())
    assert r["statusCode"] == 422 and body(r)["error"]["code"] == "idempotency_key_reused"


def test_in_flight_duplicate_gets_409_with_retry_after(env):
    runtime, _ = env
    d = h.get_deps()
    pk = d.store.make_pk("alice", "key-12345678")
    import hashlib

    d.store.begin(pk, hashlib.sha256(json.dumps({"m": "hi", "s": "s1"}, sort_keys=True).encode()).hexdigest())
    r = h.lambda_handler(event(), Ctx())
    assert r["statusCode"] == 409 and "Retry-After" in r["headers"] and not runtime.calls


def test_keys_do_not_collide_across_users(env):
    runtime, _ = env
    h.lambda_handler(event(actor="alice"), Ctx())
    r = h.lambda_handler(event(actor="bob"), Ctx())
    assert r["statusCode"] == 200 and len(runtime.calls) == 2


@pytest.mark.parametrize("key", [None, "short", "has space in it!!", "x" * 129])
def test_bad_idempotency_key(env, key):
    r = h.lambda_handler(event(key=key), Ctx())
    assert r["statusCode"] == 400 and body(r)["error"]["code"] == "invalid_idempotency_key"


@pytest.mark.parametrize("b", [{}, {"message": ""}, {"message": 5}, {"message": "x" * 4001}, {"message": "ok", "session_id": "../x"}])
def test_bad_body(env, b):
    assert h.lambda_handler(event(body=b), Ctx())["statusCode"] == 400


def test_missing_actor_is_401_and_actor_in_body_is_ignored(env):
    runtime, _ = env
    assert h.lambda_handler(event(actor=None), Ctx())["statusCode"] == 401
    h.lambda_handler(event(actor="alice", body={"message": "hi", "actor_id": "mallory", "user_id": "mallory"}), Ctx())
    assert runtime.calls[0]["actor"] == "alice" and runtime.calls[0]["payload"]["actor_id"] == "alice"


def test_runtime_session_is_bound_to_actor(env):
    runtime, _ = env
    h.lambda_handler(event(actor="alice", key="key-aaaaaaaa"), Ctx())
    h.lambda_handler(event(actor="bob", key="key-bbbbbbbb"), Ctx())
    a, b = runtime.calls[0]["runtime_session_id"], runtime.calls[1]["runtime_session_id"]
    assert a != b and len(a) >= 33 and len(b) >= 33


def test_throttle_is_retried_with_jitter_then_succeeds(env):
    runtime, sleeps = env
    runtime.script = [RuntimeThrottled("t"), RuntimeUnavailable("u"), "finally"]
    r = h.lambda_handler(event(), Ctx())
    assert r["statusCode"] == 200 and body(r)["reply"] == "finally"
    assert len(runtime.calls) == 3 and len(sleeps) == 2 and all(0 <= s <= 2 for s in sleeps)


def test_retries_are_bounded_and_key_is_released(env):
    runtime, _ = env
    runtime.script = [RuntimeUnavailable("u")] * 3
    r = h.lambda_handler(event(), Ctx())
    assert r["statusCode"] == 503 and len(runtime.calls) == 3
    again = h.lambda_handler(event(), Ctx())  # same key works because the failed attempt was released
    assert again["statusCode"] == 200 and "Idempotent-Replayed" not in again["headers"]


def test_no_retry_when_lambda_time_is_nearly_up(env):
    runtime, _ = env
    runtime.script = [RuntimeThrottled("t")] * 3
    r = h.lambda_handler(event(), Ctx(ms=1000))
    assert r["statusCode"] == 429 and len(runtime.calls) == 1


def test_timeout_and_rejection_are_not_retried(env):
    runtime, _ = env
    runtime.script = [RuntimeTimeout("t")]
    assert h.lambda_handler(event(key="key-timeout1"), Ctx())["statusCode"] == 504
    runtime.script = [RuntimeRejected("AccessDeniedException")]
    r = h.lambda_handler(event(key="key-reject01"), Ctx())
    assert r["statusCode"] == 502 and "AccessDenied" not in r["body"]  # internals not leaked
    assert len(runtime.calls) == 2


def test_health_and_unknown_route(env):
    assert h.lambda_handler(event(route=("GET", "/v1/health"), actor=None, key=None), Ctx())["statusCode"] == 200
    assert h.lambda_handler(event(route=("GET", "/v1/nope")), Ctx())["statusCode"] == 404


def test_traceparent_is_forwarded_when_valid(env):
    runtime, _ = env
    tp = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
    h.lambda_handler(event(headers={"traceparent": tp}), Ctx())
    assert runtime.calls[0]["trace_parent"] == tp
    h.lambda_handler(event(key="key-87654321", headers={"traceparent": "garbage"}), Ctx())
    assert runtime.calls[1]["trace_parent"] != "garbage"


def test_logs_never_contain_message_text(env, caplog):
    caplog.set_level(logging.INFO, logger="adapter")
    h.lambda_handler(event("my secret plans 4111"), Ctx())
    assert caplog.records and all("secret plans" not in r.getMessage() for r in caplog.records)


def test_cors_header_is_the_single_allowed_origin(env):
    import dataclasses

    d = h.get_deps()
    d.settings = dataclasses.replace(d.settings, allowed_origin="https://d1.cloudfront.net")
    ok = h.lambda_handler(event(), Ctx())
    assert ok["headers"]["Access-Control-Allow-Origin"] == "https://d1.cloudfront.net"
    bad = h.lambda_handler(event(key=None), Ctx())
    assert bad["headers"]["Access-Control-Allow-Origin"] == "https://d1.cloudfront.net"
    replay = h.lambda_handler(event(), Ctx())
    assert replay["headers"]["Access-Control-Allow-Origin"] == "https://d1.cloudfront.net"
    assert "*" not in ok["headers"]["Access-Control-Allow-Origin"]


def test_no_cors_header_without_configured_origin(env):
    assert "Access-Control-Allow-Origin" not in h.lambda_handler(event(), Ctx())["headers"]
