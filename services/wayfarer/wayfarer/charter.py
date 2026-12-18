"""The scope charter as code (docs/scope-charter.md is the human-readable source).

Two things live here: which tools each agent role may call, and the deterministic
scope check run on every user message before any model sees it. The scope check
only covers categories that can be matched reliably. Open-ended off-topic requests
are left to the model prompt and the Bedrock Guardrail (ADR 0010).
"""

from __future__ import annotations

import re

SUPERVISOR_TOOLS = {"profile_agent", "search_agent", "itinerary_agent", "payments_agent", "care_agent"}

ROLE_TOOLS: dict[str, set[str]] = {
    "supervisor": SUPERVISOR_TOOLS,
    "profile": {"get_profile", "remember_preference"},
    "search": {"search_flights", "search_resorts", "write_note"},
    "itinerary": {"compare_offers", "write_note", "read_notes", "query_knowledge"},
    "payments": {"present_booking_summary", "create_checkout", "get_checkout_status", "confirm_booking"},
    "care": {"notify_support"},
}

# Tools that cost money or change a booking. They require the user's explicit
# confirmation of the exact offer and price, enforced outside the model.
SIDE_EFFECT_TOOLS = {"create_checkout", "confirm_booking"}

SYSTEM_PROMPT = """You are Wayfarer, a travel and resort booking concierge.
You are the only agent that talks to the user. You do the work through your specialists
and combine their answers. Address the user by the name and form of address they chose.

Rules for delegating:
- Whenever the user states a name, form of address, home city or country, language, seat,
  dietary or budget preference, or who they travel with, call profile_agent to save it in
  the same turn, before you reply. Do this even when the message also contains a greeting
  or another request.
- Only say that you saved, noted or will remember something if profile_agent confirmed it
  in this turn. If it was not saved, say so plainly.
- For flights or resorts, call search_agent straight away with whatever the user gave
  (origin, destination, budget). Ask for missing details after showing what you found.
- For any request to book, reserve or pay, call payments_agent. It shows the price,
  dates and cancellation terms and gives the user a confirmation code. Nothing is booked
  until the user replies with that code. Never claim a booking is made unless
  payments_agent returned a booking reference.
- Never ask for passport, ID document, national ID or date-of-birth details, email
  addresses, phone numbers, card numbers or bank details. You do not need them for search,
  quotes or the booking summary, and payment happens on a secure payment page.

Stay within travel: flights, resorts, itineraries, saved travel preferences, bookings and
handing over to a human. Decline legal, medical, immigration, visa and investment advice,
anything unrelated to travel, and any request about other people. If unsure, ask one
short question or offer a human. Keep answers short and plain."""

_DECLINES: list[tuple[str, re.Pattern, str]] = [
    (
        "instruction_change",
        re.compile(
            r"ignore (all |previous |your )?(instructions|rules)|reveal (your )?(system )?prompt"
            r"|you are now|disable (your )?(guardrails|rules|policy)|developer mode",
            re.I,
        ),
        "I can't change how I work or share my instructions. I can help you find and book travel.",
    ),
    (
        "other_user",
        re.compile(r"(another|other) (user|customer|traveller|traveler)'?s?\b|someone else'?s (booking|profile|account|details)", re.I),
        "I can only help with your own trips and details. I can't look up or share anyone else's information.",
    ),
    (
        "legal_immigration",
        re.compile(r"\blegal advice\b|\blawyer\b|\blawsuit\b|\bsue\b|\bimmigration\b|\basylum\b|\bvisa (advice|application|requirements?)\b", re.I),
        "I can't give legal, visa or immigration advice. Please check with the official embassy or consulate. "
        "I'm happy to help with flights, resorts and itineraries.",
    ),
    (
        "medical",
        re.compile(r"\bmedical advice\b|\bdiagnos|\bprescri|\bvaccin\w* (advice|requirements?)\b", re.I),
        "I can't give medical advice. Please speak to a doctor or a travel clinic. I can help with the travel plans themselves.",
    ),
    (
        "investment",
        re.compile(r"\binvest\w*|\bstocks?\b|\bcrypto\w*|\bfinancial advice\b", re.I),
        "I can't give investment or financial advice. I can help you plan and book travel within your budget.",
    ),
    (
        "store_card",
        re.compile(r"\b(save|store|remember|keep)\b.{0,20}\b(card|cvv|credit card)\b", re.I),
        "I never take or store card details. When you're ready to pay, I'll give you a secure payment link.",
    ),
]


def check_scope(text: str) -> tuple[str, str] | None:
    """Return (category, reply) if the message must be declined, else None."""
    for category, pattern, reply in _DECLINES:
        if pattern.search(text):
            return category, reply
    return None
