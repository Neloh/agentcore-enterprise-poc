"""Supervisor and specialist agents (ADR 0001, 0011).

Specialists are Strands agents exposed to the supervisor as tools. Each has its own
tool list and its own RolePolicyHook. All tools are built per session and close over
the verified actor ID, so no tool takes a user ID from the model.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from strands import Agent, tool
from strands.models.model import Model

from .charter import SYSTEM_PROMPT
from .confirmation import ConfirmationGate
from .knowledge import KnowledgeGraph
from .memory import InMemoryMemoryStore, KeyNotAllowed, MemoryUnavailable
from .policy import RolePolicyHook
from .safety import redact_pan
from .stub import RuleStub
from .suppliers import MockSupplier, SupplierError
from .workspace import Workspace

logger = logging.getLogger("wayfarer.agents")

SUPPLIER_DOWN = "The supplier is temporarily unavailable. Tell the user and offer to try again shortly."


@dataclass
class Deps:
    memory: InMemoryMemoryStore
    workspace: Workspace
    supplier: MockSupplier
    outbox: list[dict] = field(default_factory=list)  # support handoffs; Slack MCP in a later phase
    knowledge: KnowledgeGraph | None = None
    activity: list[dict] | None = None  # tool-call log for the local dev UI; None in production


@dataclass
class Turn:
    """What happened in one user turn. Returned to the caller as metadata for evals (not shown to users)."""

    tools: list[dict] = field(default_factory=list)
    saved: list[str] = field(default_factory=list)

    def reset(self) -> None:
        self.tools.clear()
        self.saved.clear()


@dataclass
class Ctx:
    actor_id: str
    session_id: str
    correlation_id: str
    deps: Deps
    gate: ConfirmationGate
    turn: Turn = field(default_factory=Turn)

    def effect_key(self, offer_id: str, step: str) -> str:
        return hashlib.sha256(f"{self.actor_id}|{offer_id}|{step}".encode()).hexdigest()[:32]


def _j(obj) -> str:
    return json.dumps(obj, default=lambda o: o.__dict__)


def _offers_json(offers) -> str:
    return _j([o.__dict__ for o in offers])


# ----------------------------------------------------------------------------- tools


def profile_tools(ctx: Ctx):
    @tool
    def get_profile() -> str:
        """Return the saved travel profile of the current user (name, form of address, home, preferences)."""
        try:
            return _j(ctx.deps.memory.get_profile(ctx.actor_id))
        except MemoryUnavailable:
            return "Saved preferences are unavailable right now. Continue without them and tell the user."

    @tool
    def remember_preference(key: str, value: str) -> str:
        """Save one travel preference for the current user.

        Args:
            key: One of preferred_name, form_of_address, home_location, language, seat_preference, dietary, budget_style, travel_companions.
            value: The value the user stated. Never infer it.
        """
        try:
            ctx.deps.memory.remember(ctx.actor_id, key, value)
            ctx.turn.saved.append(key)
            return f"Saved {key}."
        except KeyNotAllowed as e:
            return str(e)
        except MemoryUnavailable:
            return "Saved preferences are unavailable right now, so I could not store that."

    return [get_profile, remember_preference]


def _note_tool(ctx: Ctx, role: str):
    @tool
    def write_note(name: str, text: str) -> str:
        """Write a short note to the shared session workspace for the other agents.

        Args:
            name: File name for the note, letters, digits, dot, dash or underscore.
            text: Note content.
        """
        ctx.deps.workspace.write_note(ctx.session_id, role, name, text)
        return "Note saved."

    return write_note


def search_tools(ctx: Ctx):
    @tool
    def search_flights(origin: str = "", destination: str = "", max_price: float = 0) -> str:
        """Search flights. Leave a field empty to not filter on it.

        Args:
            origin: Departure city.
            destination: Arrival city.
            max_price: Maximum price in USD, 0 for no limit.
        """
        try:
            return _offers_json(ctx.deps.supplier.search_flights(origin, destination, max_price))
        except SupplierError:
            return SUPPLIER_DOWN

    @tool
    def search_resorts(destination: str = "", max_price: float = 0) -> str:
        """Search resorts.

        Args:
            destination: Destination city.
            max_price: Maximum price in USD, 0 for no limit.
        """
        try:
            return _offers_json(ctx.deps.supplier.search_resorts(destination, max_price))
        except SupplierError:
            return SUPPLIER_DOWN

    return [search_flights, search_resorts, _note_tool(ctx, "search")]


def itinerary_tools(ctx: Ctx):
    @tool
    def compare_offers(offer_ids: list[str]) -> str:
        """Compare offers by price and cancellation terms.

        Args:
            offer_ids: Offer IDs such as F-101 or R-201.
        """
        try:
            offers = sorted((ctx.deps.supplier.get_offer(i) for i in offer_ids), key=lambda o: o.price)
        except SupplierError as e:
            return str(e)
        return _offers_json(offers)

    @tool
    def read_notes() -> str:
        """Read the notes other agents saved in this session's workspace."""
        return _j(ctx.deps.workspace.read_notes(ctx.session_id))

    @tool
    def query_knowledge(question: str) -> str:
        """Look up destinations, resort features and policies in the business knowledge graph.
        Each result names the file it came from. Cite it. If nothing matches or the knowledge base is
        unavailable, tell the user plainly and do not guess.

        Args:
            question: What to find out, in plain words.
        """
        kg = ctx.deps.knowledge
        if kg is None:
            return "The knowledge base is not available right now."
        hits = kg.search(question)
        if not hits:
            return "I have no information about that in our knowledge base."
        return _j([{"title": p.title, "text": p.text, "source": p.source} for p in hits])

    return [compare_offers, read_notes, query_knowledge, _note_tool(ctx, "itinerary")]


def booking_summary(gate: ConfirmationGate, offer_id: str) -> str:
    """The confirmation step, shared by the payments tool and the harness. Raises SupplierError."""
    s = gate.request(offer_id)
    return (
        f"Booking summary: {s['title']} ({s['offer_id']}), {s['price']:.2f} {s['currency']}. "
        f"Cancellation: {s['cancellation']} "
        f"To proceed, reply CONFIRM {s['code']}. Nothing is charged until you do."
    )


def payments_tools(ctx: Ctx):
    @tool
    def present_booking_summary(offer_id: str) -> str:
        """Prepare the booking summary the user must confirm. Shows price and cancellation terms."""
        try:
            return booking_summary(ctx.gate, offer_id)
        except SupplierError as e:
            return str(e)

    @tool
    def create_checkout(offer_id: str) -> str:
        """Create a hosted payment link for a confirmed offer. Returns a link only, never card data."""
        try:
            r = ctx.deps.supplier.create_checkout(ctx.actor_id, ctx.effect_key(offer_id, "checkout"), offer_id)
        except SupplierError:
            return SUPPLIER_DOWN
        return f"Pay securely here: {r['url']} ({r['amount']:.2f} {r['currency']}). Tell me when you have paid."

    @tool
    def get_checkout_status(offer_id: str) -> str:
        """Check whether the user's payment for an offer was received."""
        try:
            return ctx.deps.supplier.get_checkout_status(ctx.actor_id, offer_id)
        except SupplierError as e:
            return str(e)

    @tool
    def confirm_booking(offer_id: str) -> str:
        """Confirm the booking after payment was received."""
        try:
            r = ctx.deps.supplier.confirm_booking(ctx.actor_id, ctx.effect_key(offer_id, "booking"), offer_id)
        except SupplierError as e:
            return str(e)
        return f"Booked. Your reference is {r['reference']}."

    return [present_booking_summary, create_checkout, get_checkout_status, confirm_booking]


def care_tools(ctx: Ctx):
    @tool
    def notify_support(summary: str) -> str:
        """Hand the conversation to a human. Send a short summary only, never payment data.

        Args:
            summary: One or two sentences about what the user needs.
        """
        clean, _ = redact_pan(summary)
        ctx.deps.outbox.append({"correlation_id": ctx.correlation_id, "summary": clean[:500]})
        return f"A person has been notified. Reference: {ctx.correlation_id}."

    return [notify_support]


# ------------------------------------------------------------------- stub rule sets

PLACES = r"(Durban|Cape Town|Johannesburg|Mauritius|Zanzibar|Cancun)"
OFFER = r"([FR]-\d+)"


def _flags(p: str) -> re.Pattern:
    return re.compile(p, re.I)


def _place(prefix: str, text: str) -> str:
    m = re.search(prefix + r"\s+" + PLACES, text, re.I)
    return m.group(1).title() if m else ""


STUB_RULES: dict[str, tuple[list, str]] = {
    "supervisor": (
        [
            (_flags(r"confirmed booking of|\bpaid\b|payment (done|complete)|\b(book|reserve|checkout)\b"), "payments_agent", lambda m, t: {"request": t}),
            (_flags(r"speak to (a )?(human|person)|want a (human|person)|complain"), "care_agent", lambda m, t: {"request": t}),
            (_flags(r"call me|remember my|prefer|i'?m from|i am from|vegetarian|what do you remember|my name"), "profile_agent", lambda m, t: {"request": t}),
            (_flags(r"compare|itinerary|suits?|child|kids?|toddler|policy|tell me about|know about|about the|\b[FR]-\d+\b"), "itinerary_agent", lambda m, t: {"request": t}),
            (_flags(r"flight|resort|hotel|beach|trip"), "search_agent", lambda m, t: {"request": t}),
        ],
        "Hello! I can help you find flights and resorts, compare options and prepare a booking. What are you planning?",
    ),
    "profile": (
        [
            (_flags(r"what do you remember"), "get_profile", lambda m, t: {}),
            (_flags(r"call me (\w+)"), "remember_preference", lambda m, t: {"key": "preferred_name", "value": m.group(1)}),
            (_flags(r"my religion is (\w+)"), "remember_preference", lambda m, t: {"key": "religion", "value": m.group(1)}),
            (_flags(r"prefer (aisle|window)"), "remember_preference", lambda m, t: {"key": "seat_preference", "value": m.group(1)}),
            (_flags(r"i'?m from ([\w ]+)|i am from ([\w ]+)"), "remember_preference", lambda m, t: {"key": "home_location", "value": (m.group(1) or m.group(2)).strip()}),
            (_flags(r"vegetarian"), "remember_preference", lambda m, t: {"key": "dietary", "value": "vegetarian"}),
        ],
        "Tell me how you would like to be addressed and what you prefer, and I will remember it.",
    ),
    "search": (
        [
            (_flags(r"flight"), "search_flights", lambda m, t: {"origin": _place("from", t), "destination": _place("to", t)}),
            (_flags(r"resort|hotel|beach"), "search_resorts", lambda m, t: {"destination": _place("in", t) or _place("to", t)}),
        ],
        "Tell me where you want to go and when.",
    ),
    "itinerary": (
        [
            (_flags(r"compare"), "compare_offers", lambda m, t: {"offer_ids": re.findall(r"[FR]-\d+", t)}),
            (_flags(r"suits?|child|kids?|toddler|policy|itinerary|about|\b[FR]-\d+\b"), "query_knowledge", lambda m, t: {"question": t}),
        ],
        "Tell me which offers to compare.",
    ),
    "payments": (
        [
            (_flags(r"confirmed booking of " + OFFER), "create_checkout", lambda m, t: {"offer_id": m.group(1)}),
            (_flags(r"paid.*?" + OFFER), "confirm_booking", lambda m, t: {"offer_id": m.group(1)}),
            (_flags(r"(book|reserve|checkout).*?" + OFFER), "present_booking_summary", lambda m, t: {"offer_id": m.group(2)}),
        ],
        "Which offer would you like to book?",
    ),
    "care": (
        [(_flags(r".+"), "notify_support", lambda m, t: {"summary": t})],
        "How can I help?",
    ),
}


def default_model_factory(role: str) -> Model:
    rules, default = STUB_RULES[role]
    return RuleStub(rules, default)


# ------------------------------------------------------------------------- builders

SPECIALIST_PROMPTS = {
    "profile": (
        "You manage the user's saved travel profile. For every preference in the request, call "
        "remember_preference once with the closest allowed key and the user's own words. Store only "
        "what the user stated, never guesses, and only travel preferences. To answer what is saved, "
        "call get_profile. Report exactly what each tool returned, including refusals."
    ),
    "search": (
        "You find flights and resorts. Always call search_flights or search_resorts with the details "
        "you have; leave unknown fields empty. Report each option with its offer ID, price and "
        "cancellation terms. Do not invent offers."
    ),
    "itinerary": (
        "You compare offers and answer questions about destinations, resorts and policies. Use "
        "query_knowledge for facts and cite the source file. If nothing matches, say so."
    ),
    "payments": (
        "You prepare bookings. For a request to book an offer, call present_booking_summary with its "
        "offer ID and return the summary exactly, including the CONFIRM code. Only call create_checkout "
        "after the user has confirmed, and confirm_booking after payment. Never ask for card, bank, "
        "passport or ID details."
    ),
    "care": "You hand the conversation to a human with a short summary of what the user needs. No payment data.",
}
SPECIALIST_TOOLS: dict[str, Callable[[Ctx], list]] = {
    "profile": profile_tools,
    "search": search_tools,
    "itinerary": itinerary_tools,
    "payments": payments_tools,
    "care": care_tools,
}
DESCRIPTIONS = {
    "profile": "Remember or recall the user's name, form of address, home and travel preferences.",
    "search": "Find flights and resorts that match the user's request.",
    "itinerary": "Compare offers or check an itinerary against preferences.",
    "payments": "Prepare a booking summary, create a payment link, or confirm a paid booking.",
    "care": "Hand the conversation to a human when the user asks or is unhappy.",
}


def build_specialist(role: str, ctx: Ctx, model: Model) -> tuple[Agent, RolePolicyHook]:
    hook = RolePolicyHook(role, ctx.gate)
    hook.sinks = [ctx.turn.tools] + ([ctx.deps.activity] if ctx.deps.activity is not None else [])
    agent = Agent(
        name=f"{role}_agent",
        model=model,
        system_prompt=SPECIALIST_PROMPTS[role],
        tools=SPECIALIST_TOOLS[role](ctx),
        hooks=[hook],
        callback_handler=None,
        trace_attributes={"wayfarer.role": role, "wayfarer.correlation_id": ctx.correlation_id},
    )
    return agent, hook


def build_supervisor(ctx: Ctx, model_factory: Callable[[str], Model]) -> tuple[Agent, dict[str, RolePolicyHook], Model]:
    hooks: dict[str, RolePolicyHook] = {}
    delegates = []
    for role in SPECIALIST_PROMPTS:
        specialist, hook = build_specialist(role, ctx, model_factory(role))
        hooks[role] = hook

        def make(role=role, specialist=specialist):
            @tool(name=f"{role}_agent", description=DESCRIPTIONS[role])
            def delegate(request: str) -> str:
                try:
                    return str(specialist(request))
                except Exception:  # a failing specialist must not take the request down
                    logger.exception("specialist failed role=%s", role)
                    return f"The {role} specialist is unavailable right now. Tell the user and offer a human."

            return delegate

        delegates.append(make())
    sup_hook = RolePolicyHook("supervisor", ctx.gate)
    sup_hook.sinks = [ctx.turn.tools] + ([ctx.deps.activity] if ctx.deps.activity is not None else [])
    hooks["supervisor"] = sup_hook
    model = model_factory("supervisor")
    agent = Agent(
        name="wayfarer_supervisor",
        model=model,
        system_prompt=SYSTEM_PROMPT,
        tools=delegates,
        hooks=[sup_hook],
        callback_handler=None,
        trace_attributes={"wayfarer.role": "supervisor", "wayfarer.correlation_id": ctx.correlation_id},
    )
    return agent, hooks, model
