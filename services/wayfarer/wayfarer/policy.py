"""Per-agent tool policy as a Strands hook (ADR 0010, layer 4)."""

from __future__ import annotations

import json
import logging
from typing import Any

from strands.hooks import BeforeInvocationEvent, BeforeToolCallEvent, HookProvider, HookRegistry

from .charter import ROLE_TOOLS, SIDE_EFFECT_TOOLS
from .confirmation import ConfirmationGate

logger = logging.getLogger("wayfarer.policy")


class RolePolicyHook(HookProvider):
    def __init__(self, role: str, gate: ConfirmationGate, max_calls: int = 6):
        self.role = role
        self.gate = gate
        self.max_calls = max_calls
        self._calls = 0
        self.denials: list[tuple[str, str]] = []
        self.sinks: list[list[dict]] = []  # per-turn record and, in the local UI, the activity panel

    def register_hooks(self, registry: HookRegistry, **_: Any) -> None:
        registry.add_callback(BeforeInvocationEvent, self._reset)
        registry.add_callback(BeforeToolCallEvent, self._check)

    def _reset(self, _event: Any) -> None:
        self._calls = 0

    def decide(self, tool_name: str, tool_input: dict[str, Any]) -> str | None:
        if tool_name not in ROLE_TOOLS.get(self.role, set()):
            return f"The {self.role} agent is not allowed to use '{tool_name}'."
        if self._calls >= self.max_calls:
            return f"Tool call budget of {self.max_calls} per request exhausted."
        if tool_name in SIDE_EFFECT_TOOLS and not self.gate.is_confirmed(tool_input.get("offer_id")):
            return (
                "This needs the user's explicit confirmation of the exact offer and price first. "
                "Show the booking summary and ask them to reply CONFIRM with the code."
            )
        return None

    def _check(self, event: BeforeToolCallEvent) -> None:
        name = event.tool_use["name"]
        reason = self.decide(name, event.tool_use.get("input") or {})
        self._calls += 1
        entry = {"agent": self.role, "tool": name, "allowed": reason is None, "reason": reason or ""}
        for sink in self.sinks:
            sink.append(entry)
        logger.info(json.dumps({"event": "tool_call", **{k: v for k, v in entry.items() if k != "reason"}}))
        if reason:
            logger.warning("tool denied role=%s tool=%s reason=%s", self.role, name, reason)
            self.denials.append((name, reason))
            event.cancel_tool = reason
