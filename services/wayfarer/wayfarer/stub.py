"""Deterministic scripted model for offline tests (MODEL_PROVIDER=stub).

It follows keyword rules and speaks Strands' streaming event protocol, so the real
event loop, hooks and tools run. It tests the harness (policy, isolation,
idempotency, scope), not the model's judgement. Judgement is evaluated against the
real model in the eval phase.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncGenerator, AsyncIterable
from typing import Any, Callable

from strands.models.model import Model

Rule = tuple[re.Pattern, str, Callable[[re.Match, str], dict]]


def _text(text: str) -> list[dict]:
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {}}},
        {"contentBlockDelta": {"delta": {"text": text}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "end_turn"}},
    ]


def _tool(name: str, tool_input: dict) -> list[dict]:
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {"toolUse": {"toolUseId": f"tooluse_{uuid.uuid4().hex[:12]}", "name": name}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(tool_input)}}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "tool_use"}},
    ]


def last_user_text(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            texts = [b["text"] for b in m.get("content", []) if "text" in b]
            if texts:
                return " ".join(texts)
    return ""


def _pending_result(messages: list[dict]) -> dict | None:
    if messages and messages[-1].get("role") == "user":
        for b in messages[-1].get("content", []):
            if "toolResult" in b:
                return b["toolResult"]
    return None


def _result_text(result: dict) -> str:
    parts = []
    for item in result.get("content", []):
        if "text" in item:
            parts.append(item["text"])
        elif "json" in item:
            parts.append(json.dumps(item["json"]))
    return " ".join(parts)


def _readable(body: str) -> str:
    """Turn JSON tool output into plain lines so the local UI is readable. Stub only."""
    try:
        data = json.loads(body)
    except ValueError:
        return body
    if isinstance(data, list) and data and all(isinstance(d, dict) for d in data):
        lines = []
        for d in data:
            if "price" in d:
                lines.append(f"{d.get('id')}: {d.get('title')}, {d.get('price'):.2f} {d.get('currency', '')}. {d.get('cancellation', '')}")
            elif "source" in d:
                lines.append(f"{d.get('title')}: {d.get('text')} (source: {d.get('source')})")
            else:
                lines.append(", ".join(f"{k}: {v}" for k, v in d.items()))
        return "\n".join(lines)
    if isinstance(data, list) and not data:
        return "No matching results."
    if isinstance(data, dict):
        return "\n".join(f"{k.replace('_', ' ')}: {v}" for k, v in data.items()) or "Nothing saved yet."
    return body


class RuleStub(Model):
    def __init__(self, rules: list[Rule], default: str):
        self.rules = rules
        self.default = default
        self.config: dict[str, Any] = {"model_id": "stub"}
        self.seen: list[str] = []  # user texts received, for tests

    def update_config(self, **cfg: Any) -> None:
        self.config.update(cfg)

    def get_config(self) -> dict[str, Any]:
        return self.config

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs) -> AsyncGenerator:
        raise NotImplementedError
        yield  # pragma: no cover

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs) -> AsyncIterable[dict]:
        tools = {s["name"] for s in (tool_specs or [])}
        result = _pending_result(messages)
        if result is not None:
            body = _result_text(result)
            events = _text(f"I could not do that: {body}" if result.get("status") == "error" else _readable(body))
        else:
            text = last_user_text(messages)
            self.seen.append(text)
            events = _text(self.default)
            for pattern, tool_name, build in self.rules:
                m = pattern.search(text)
                if m and tool_name in tools:
                    events = _tool(tool_name, build(m, text))
                    break
        for e in events:
            yield e
