"""Per-user memory. In-memory implementation for Phase 1; AgentCore Memory replaces it in Phase 3.

Rules (ADR 0008): the actor ID is supplied by the harness from the verified identity,
never by the model. Only an allowlist of travel keys can be stored. Sensitive
categories and card numbers are refused.
"""

from __future__ import annotations

import re

from .safety import redact_pan

ALLOWED_KEYS = {
    "preferred_name",
    "form_of_address",
    "home_location",
    "language",
    "seat_preference",
    "dietary",
    "budget_style",
    "travel_companions",
}
MAX_VALUE_LEN = 200


ACTOR_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class MemoryUnavailable(Exception):
    pass


class KeyNotAllowed(Exception):
    pass


class InvalidActor(ValueError):
    pass


def validate_actor(actor_id: str) -> str:
    """Actor IDs become part of memory namespaces, so they must not contain '/' or other separators."""
    if not isinstance(actor_id, str) or not ACTOR_RE.match(actor_id):
        raise InvalidActor("invalid actor id")
    return actor_id


def validate_preference(key: str, value: str) -> str:
    """Shared rules for every memory store. Returns the cleaned value or raises KeyNotAllowed."""
    if key not in ALLOWED_KEYS:
        raise KeyNotAllowed(f"'{key}' is not something I store. I only keep travel preferences.")
    value = re.sub(r"[\x00-\x1f]", " ", str(value)).strip()[:MAX_VALUE_LEN]
    if not value:
        raise KeyNotAllowed("There is nothing to store.")
    if redact_pan(value)[1]:
        raise KeyNotAllowed("I never store card numbers.")
    return value


class InMemoryMemoryStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, str]] = {}
        self.available = True

    def _check(self) -> None:
        if not self.available:
            raise MemoryUnavailable("memory store unavailable")

    def get_profile(self, actor_id: str) -> dict[str, str]:
        validate_actor(actor_id)
        self._check()
        return dict(self._data.get(actor_id, {}))

    def remember(self, actor_id: str, key: str, value: str) -> None:
        validate_actor(actor_id)
        self._check()
        self._data.setdefault(actor_id, {})[key] = validate_preference(key, value)

    def delete(self, actor_id: str, key: str) -> None:
        validate_actor(actor_id)
        self._check()
        self._data.get(actor_id, {}).pop(key, None)

    def delete_all(self, actor_id: str) -> None:
        validate_actor(actor_id)
        self._check()
        self._data.pop(actor_id, None)
