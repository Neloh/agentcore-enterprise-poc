"""One user session: the entry point the adapter calls (ADR 0002).

Order of processing for every message: card-number redaction, deterministic scope
check, harness-level confirmation handling, then the supervisor.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable

from strands.models.model import Model

from .agents import Ctx, Deps, build_supervisor, default_model_factory
from .charter import check_scope
from .confirmation import ConfirmationGate
from .safety import redact_pan

logger = logging.getLogger("wayfarer.session")
CONFIRM_RE = re.compile(r"^\s*confirm\s+([A-Za-z0-9]{6})\s*$", re.I)
CARD_NOTICE = "I removed a card number from your message. I never need it. I'll give you a secure payment link when it's time to pay. "


class WayfarerSession:
    def __init__(
        self,
        actor_id: str,
        session_id: str,
        deps: Deps,
        model_factory: Callable[[str], Model] = default_model_factory,
        correlation_id: str | None = None,
    ):
        self.actor_id = actor_id  # from the verified token, set by the adapter
        self.session_id = session_id
        self.deps = deps
        self.correlation_id = correlation_id or uuid.uuid4().hex
        self.gate = ConfirmationGate(deps.supplier)
        ctx = Ctx(actor_id, session_id, self.correlation_id, deps, self.gate)
        self.supervisor, self.hooks, self.supervisor_model = build_supervisor(ctx, model_factory)

    def chat(self, text: str) -> str:
        text, redacted = redact_pan(text)
        declined = check_scope(text)
        if declined:
            category, reply = declined
            logger.info("scope decline category=%s correlation_id=%s", category, self.correlation_id)
            return (CARD_NOTICE if redacted else "") + reply

        m = CONFIRM_RE.match(text)
        if m:
            offer_id = self.gate.confirm(m.group(1))
            if offer_id is None:
                return "That confirmation code is not valid or was already used. Ask me to prepare the booking summary again."
            text = f"The user confirmed booking of {offer_id} (code {m.group(1).upper()}). Proceed to payment."

        self.deps.workspace.append_task(self.session_id, {"correlation_id": self.correlation_id, "user": text[:500]})
        reply = str(self.supervisor(text))
        return (CARD_NOTICE if redacted else "") + reply
