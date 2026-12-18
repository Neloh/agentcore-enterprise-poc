"""Confirm-before-effect gate (ADR 0010).

The model can ask for a confirmation to be requested, but only the harness can
mark one as given, and only when the user types 'CONFIRM <code>' themselves.
A confirmation is bound to the offer and the price shown. If the price changes,
it no longer counts.
"""

from __future__ import annotations

import secrets

from .suppliers import MockSupplier


class ConfirmationGate:
    def __init__(self, supplier: MockSupplier):
        self._supplier = supplier
        self._pending: dict[str, tuple[str, float]] = {}
        self._confirmed: dict[str, float] = {}

    def request(self, offer_id: str) -> dict:
        offer = self._supplier.get_offer(offer_id)  # price comes from the supplier, not the agent
        code = secrets.token_hex(3).upper()
        self._pending[code] = (offer_id, offer.price)
        return {
            "code": code,
            "offer_id": offer_id,
            "title": offer.title,
            "price": offer.price,
            "currency": offer.currency,
            "cancellation": offer.cancellation,
        }

    def confirm(self, code: str) -> str | None:
        """Called by the harness only, never exposed as a tool."""
        entry = self._pending.pop(code.upper(), None)
        if entry is None:
            return None
        offer_id, price = entry
        self._confirmed[offer_id] = price
        return offer_id

    def is_confirmed(self, offer_id: str | None) -> bool:
        if not offer_id or offer_id not in self._confirmed:
            return False
        try:
            return self._supplier.get_offer(offer_id).price == self._confirmed[offer_id]
        except Exception:
            return False
