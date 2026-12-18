"""Runtime entrypoint logic (ADR 0014). Framework-free so it can be tested without a server.

Checks before anything runs:
  1. actor_id in the payload is a valid ID.
  2. the runtime session ID equals the one derived from the actor and the client session ID.
  3. if a runtime user ID header is present, it equals actor_id.
Verified in the lab: AgentCore does NOT forward the runtime user ID header into the container
(it uses it to issue a workload access token instead), so check 3 only applies to callers that
send it directly, such as the local UI. In AWS, checks 1 and 2 plus IAM (only the adapter role
may invoke the runtime) bind a request to a user. They do not defend against a compromised
adapter role. JWT inbound auth on the runtime would (ADR 0014).
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import OrderedDict
from collections.abc import Callable

from strands.models.model import Model

from .agents import Deps, default_model_factory
from .memory import InvalidActor, MemoryUnavailable, validate_actor
from .session import WayfarerSession

logger = logging.getLogger("wayfarer.entrypoint")
USER_HEADER = "x-amzn-bedrock-agentcore-runtime-user-id"
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_MESSAGE = 4000


def derive_runtime_session_id(actor: str, session_id: str) -> str:
    """Must match services/adapter/adapter/handler.py (a test compares them)."""
    return "wf-" + hashlib.sha256(f"{actor}|{session_id}".encode()).hexdigest()[:40]


def _error(status: int, code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}, "status": status}


class Entrypoint:
    def __init__(self, deps: Deps, model_factory: Callable[[str], Model] = default_model_factory, max_sessions: int = 200):
        self.deps = deps
        self.model_factory = model_factory
        self._sessions: OrderedDict[tuple[str, str], WayfarerSession] = OrderedDict()
        self._max = max_sessions

    def _session(self, actor: str, session_id: str, correlation_id: str) -> WayfarerSession:
        key = (actor, session_id)
        if key in self._sessions:
            self._sessions.move_to_end(key)
            return self._sessions[key]
        s = WayfarerSession(actor, session_id, self.deps, self.model_factory, correlation_id)
        self._sessions[key] = s
        while len(self._sessions) > self._max:
            self._sessions.popitem(last=False)
        return s

    def handle(self, payload: dict, headers: dict, runtime_session_id: str) -> dict:
        if not isinstance(payload, dict):
            return _error(400, "invalid_request", "Payload must be a JSON object.")
        actor = payload.get("actor_id")
        try:
            validate_actor(actor)
        except InvalidActor:
            return _error(400, "invalid_actor", "Missing or invalid actor.")

        header_user = {k.lower(): v for k, v in (headers or {}).items()}.get(USER_HEADER)
        if header_user is not None and header_user != actor:
            logger.warning("actor mismatch between payload and runtime user header")
            return _error(403, "actor_mismatch", "Caller identity does not match the request.")

        session_id = payload.get("session_id", "default")
        if not isinstance(session_id, str) or not SESSION_RE.match(session_id):
            return _error(400, "invalid_session", "Invalid session id.")
        if runtime_session_id != derive_runtime_session_id(actor, session_id):
            logger.warning("runtime session id does not match actor and session")
            return _error(403, "session_mismatch", "Session does not belong to this caller.")

        correlation_id = str(payload.get("correlation_id") or "")[:64]
        op = payload.get("op", "chat")
        try:
            if op == "chat":
                message = payload.get("message")
                if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE:
                    return _error(400, "invalid_message", "Message is required.")
                session = self._session(actor, session_id, correlation_id)
                reply = session.chat(message)
                # meta is for evals and operators. The adapter passes only "reply" to the user.
                return {"reply": reply, "meta": session.last_turn}
            if op == "memory_list":
                store = self.deps.memory
                if hasattr(store, "list_records"):
                    return {"records": store.list_records(actor)}
                return {"records": [{"id": k, "text": v} for k, v in store.get_profile(actor).items()]}
            if op == "memory_forget":
                store = self.deps.memory
                result = store.delete_all(actor)
                if result is None:  # in-memory store has no report
                    return {"forgotten": True, "complete": True}
                return {"forgotten": True, "complete": result.complete, "events_deleted": result.events_deleted,
                        "records_deleted": result.records_deleted, "remaining_records": result.remaining_records,
                        "note": "Run again in a few minutes to confirm nothing reappeared."}
        except MemoryUnavailable:
            return _error(503, "memory_unavailable", "Saved preferences are unavailable right now.")
        return _error(400, "unknown_op", "Unknown operation.")
