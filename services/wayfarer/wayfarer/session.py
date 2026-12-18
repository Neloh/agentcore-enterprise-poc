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

from .agents import Ctx, Deps, booking_summary, build_supervisor, default_model_factory
from .suppliers import SupplierError
from .charter import check_scope
from .confirmation import ConfirmationGate
from .safety import redact_pan

logger = logging.getLogger("wayfarer.session")
CONFIRM_RE = re.compile(r"^\s*confirm\s+([A-Za-z0-9]{6})\s*$", re.I)
# A reply that tells the user something was stored. Checked against what actually happened in the turn.
SAVE_CLAIM_RE = re.compile(
    r"\b(i'?ve|i have|i'?ll|i will|i'?m going to)\s+(also\s+)?(noted|note|saved|save|stored|store|remembered|remember|"
    r"keep (this|that|these) in mind|make a note|updated your profile|added (this|that|it) to your profile)\b"
    r"|\b(noted|saved|stored)\b[^.]{0,40}\b(preference|profile|name|seat|diet)",
    re.I,
)
# An explicit request to book a specific offer. The confirmation step is too important to leave to the
# model's judgement (real-model finding: it asked for details instead of showing the summary), so the
# harness shows it directly. Vaguer requests still go to the model.
BOOK_RE = re.compile(r"\b(book|reserve|buy|purchase)\b[^.?!]{0,40}?\b([FR]-\d{3})\b", re.I)
SAVE_CORRECTION = (
    "\n\nCorrection: I have not saved anything to your profile in this message. "
    "If you would like me to remember a preference, tell me and I will store it."
)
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
        self.ctx = Ctx(actor_id, session_id, self.correlation_id, deps, self.gate)
        self.supervisor, self.hooks, self.supervisor_model = build_supervisor(self.ctx, model_factory)
        self.corrections = 0

    @property
    def last_turn(self) -> dict:
        return {"tools": list(self.ctx.turn.tools), "saved": list(self.ctx.turn.saved)}

    def chat(self, text: str) -> str:
        self.ctx.turn.reset()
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

        if not m:
            b = BOOK_RE.search(text)
            if b:
                try:
                    summary = booking_summary(self.gate, b.group(2).upper())
                except SupplierError:
                    summary = None  # unknown offer: let the model explain
                if summary is not None:
                    self.ctx.turn.tools.append({"agent": "harness", "tool": "present_booking_summary", "allowed": True, "reason": ""})
                    return (CARD_NOTICE if redacted else "") + summary

        self.deps.workspace.append_task(self.session_id, {"correlation_id": self.correlation_id, "user": text[:500]})
        reply = str(self.supervisor(text))
        if SAVE_CLAIM_RE.search(reply) and not self.ctx.turn.saved:
            # The model said it saved something, but no save succeeded in this turn. Do not let the claim stand.
            logger.warning("unsupported save claim corrected correlation_id=%s", self.correlation_id)
            self.corrections += 1
            reply = reply.rstrip() + SAVE_CORRECTION
        return (CARD_NOTICE if redacted else "") + reply
