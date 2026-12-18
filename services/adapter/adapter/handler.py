"""Lambda handler behind API Gateway (REST, proxy integration, Cognito authorizer).

Order for POST /v1/chat: authenticate actor from the verified token claims, validate
headers and body, idempotency begin, invoke the runtime with bounded jittered retries,
store the response, reply. The actor is never read from the request body.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import secrets
import time
from typing import Any, Callable

import boto3

from .config import Settings
from .idempotency import IdempotencyStore, Outcome
from .runtime import (
    AgentCoreRuntimeClient,
    RuntimeClient,
    RuntimeRejected,
    RuntimeThrottled,
    RuntimeTimeout,
    RuntimeUnavailable,
)

logger = logging.getLogger("adapter")
logger.setLevel(logging.INFO)

KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TRACEPARENT_RE = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")


class Deps:
    def __init__(self, settings: Settings, store: IdempotencyStore, runtime: RuntimeClient,
                 sleep: Callable[[float], None] = time.sleep):
        self.settings, self.store, self.runtime, self.sleep = settings, store, runtime, sleep


_deps: Deps | None = None


def get_deps() -> Deps:
    global _deps
    if _deps is None:
        s = Settings()
        _deps = Deps(s, IdempotencyStore(boto3.client("dynamodb"), s.table_name, s.lease_seconds, s.record_ttl_seconds),
                     AgentCoreRuntimeClient(s))
    return _deps


def _base_headers(cid: str) -> dict:
    h = {"Content-Type": "application/json", "Cache-Control": "no-store", "X-Correlation-Id": cid}
    origin = (_deps.settings.allowed_origin if _deps else "") or ""
    if origin:  # exactly one allowed origin: the hosted UI
        h.update({"Access-Control-Allow-Origin": origin, "Vary": "Origin",
                  "Access-Control-Expose-Headers": "X-Correlation-Id,Retry-After,Idempotent-Replayed"})
    return h


def _resp(status: int, body: dict, cid: str, extra: dict | None = None) -> dict:
    return {"statusCode": status, "headers": {**_base_headers(cid), **(extra or {})}, "body": json.dumps(body)}


def _err(status: int, code: str, message: str, cid: str, extra: dict | None = None) -> dict:
    return _resp(status, {"error": {"code": code, "message": message}, "correlation_id": cid}, cid, extra)


def _runtime_session_id(actor: str, session_id: str) -> str:
    # Derived from the verified actor, so a client-chosen session id can never reach another user's session.
    return "wf-" + hashlib.sha256(f"{actor}|{session_id}".encode()).hexdigest()[:40]


def _trace_parent(headers: dict[str, str]) -> str:
    tp = headers.get("traceparent", "")
    return tp if TRACEPARENT_RE.match(tp) else f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01"


def _log(cid: str, route: str, status: int, outcome: str, started: float, actor: str = "", msg_len: int = 0) -> None:
    logger.info(json.dumps({
        "correlation_id": cid, "route": route, "status": status, "outcome": outcome,
        "latency_ms": int((time.time() - started) * 1000),
        "actor": hashlib.sha256(actor.encode()).hexdigest()[:12] if actor else "",
        "message_chars": msg_len,  # never the content
    }))


def _invoke_with_retries(d: Deps, context: Any, **kw) -> str:
    last: Exception | None = None
    for attempt in range(d.settings.invoke_attempts):
        try:
            return d.runtime.invoke(**kw)
        except (RuntimeThrottled, RuntimeUnavailable) as e:
            last = e
            remaining = context.get_remaining_time_in_millis() if context else 10**6
            if attempt + 1 >= d.settings.invoke_attempts or remaining < d.settings.min_remaining_ms:
                break
            d.sleep(random.uniform(0, min(2.0, 0.25 * 2**attempt)))  # full jitter
    assert last is not None
    raise last


def lambda_handler(event: dict, context: Any = None) -> dict:
    started = time.time()
    rc = event.get("requestContext") or {}
    cid = rc.get("requestId") or secrets.token_hex(8)
    route = f'{event.get("httpMethod")} {event.get("resource")}'
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    try:
        d = get_deps()
        if route == "GET /v1/health":
            return _resp(200, {"status": "ok"}, cid)
        if route != "POST /v1/chat":
            return _err(404, "not_found", "Unknown route.", cid)
        return _chat(d, event, rc, headers, cid, route, started, context)
    except Exception:
        logger.exception(json.dumps({"correlation_id": cid, "route": route, "outcome": "unhandled"}))
        return _err(500, "internal_error", "Something went wrong. Please try again.", cid)


def _chat(d: Deps, event: dict, rc: dict, headers: dict, cid: str, route: str, started: float, context: Any) -> dict:
    s = d.settings
    actor = ((rc.get("authorizer") or {}).get("claims") or {}).get("sub")
    if not actor:
        _log(cid, route, 401, "no_actor", started)
        return _err(401, "unauthorized", "Sign in to continue.", cid)

    key = headers.get("idempotency-key", "")
    if not KEY_RE.match(key):
        _log(cid, route, 400, "bad_key", started, actor)
        return _err(400, "invalid_idempotency_key", "Send an Idempotency-Key header of 8 to 128 letters, digits, dash or underscore.", cid)

    raw = event.get("body") or ""
    if len(raw.encode()) > s.max_body_bytes:
        return _err(413, "body_too_large", "Request body is too large.", cid)
    try:
        body = json.loads(raw)
        message, session_id = body["message"], body.get("session_id", "default")
        if not isinstance(message, str) or not message.strip() or len(message) > s.max_message_chars:
            raise ValueError
        if not isinstance(session_id, str) or not SESSION_RE.match(session_id):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        _log(cid, route, 400, "bad_body", started, actor)
        return _err(400, "invalid_request", f"Send JSON with a message (1 to {s.max_message_chars} characters) and an optional session_id.", cid)

    request_hash = hashlib.sha256(json.dumps({"m": message, "s": session_id}, sort_keys=True).encode()).hexdigest()
    pk = d.store.make_pk(actor, key)
    begun = d.store.begin(pk, request_hash)

    if begun.outcome is Outcome.MISMATCH:
        _log(cid, route, 422, "key_reuse_mismatch", started, actor, len(message))
        return _err(422, "idempotency_key_reused", "This Idempotency-Key was already used with a different request.", cid)
    if begun.outcome is Outcome.IN_PROGRESS:
        _log(cid, route, 409, "in_progress", started, actor, len(message))
        return _err(409, "request_in_progress", "This request is still being processed. Retry shortly.", cid,
                    {"Retry-After": str(begun.retry_after)})
    if begun.outcome is Outcome.REPLAY:
        _log(cid, route, begun.status_code or 200, "replay", started, actor, len(message))
        return {"statusCode": begun.status_code, "body": begun.body,
                "headers": {**_base_headers(cid), "Idempotent-Replayed": "true"}}

    owner = begun.owner
    try:
        reply = _invoke_with_retries(
            d, context,
            actor=actor,
            runtime_session_id=_runtime_session_id(actor, session_id),
            payload={"actor_id": actor, "session_id": session_id, "correlation_id": cid, "message": message},
            trace_parent=_trace_parent(headers),
        )
    except (RuntimeThrottled, RuntimeUnavailable, RuntimeTimeout, RuntimeRejected) as e:
        d.store.release(pk, owner)
        status, code, text, extra = {
            RuntimeThrottled: (429, "busy", "The assistant is busy. Please retry in a moment.", {"Retry-After": "2"}),
            RuntimeUnavailable: (503, "unavailable", "The assistant is temporarily unavailable. Please retry.", {"Retry-After": "2"}),
            RuntimeTimeout: (504, "timeout", "The assistant took too long. Please retry.", {}),
            RuntimeRejected: (502, "upstream_error", "The assistant could not process this request.", {}),
        }[type(e)]
        _log(cid, route, status, type(e).__name__, started, actor, len(message))
        return _err(status, code, text, cid, extra)

    out = json.dumps({"reply": reply, "session_id": session_id, "correlation_id": cid})
    if not d.store.complete(pk, owner, 200, out):
        logger.warning(json.dumps({"correlation_id": cid, "outcome": "lost_ownership"}))
    _log(cid, route, 200, "ok", started, actor, len(message))
    return {"statusCode": 200, "body": out, "headers": _base_headers(cid)}
