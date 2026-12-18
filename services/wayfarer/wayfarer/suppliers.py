"""Mock flight/resort supplier and payment sandbox (ADR 0007, 0012). Fixture data only.

This is the tool-side of the system. It never trusts the agent: prices come from
its own catalogue, checkouts are owned by an actor, and a booking needs a PAID
checkout. Side effects are idempotent on an effect key (ADR 0003).
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import asdict, dataclass


class SupplierError(Exception):
    pass


@dataclass(frozen=True)
class Offer:
    id: str
    kind: str  # flight | resort
    title: str
    origin: str
    destination: str
    price: float
    currency: str
    cancellation: str


FIXTURES = [
    Offer("F-101", "flight", "Durban to Mauritius, direct", "Durban", "Mauritius", 420.0, "USD", "Free change up to 48h before departure; refundable minus 50 USD."),
    Offer("F-102", "flight", "Durban to Zanzibar, 1 stop", "Durban", "Zanzibar", 380.0, "USD", "Non-refundable; changes cost 80 USD."),
    Offer("F-103", "flight", "Cape Town to Mauritius, direct", "Cape Town", "Mauritius", 450.0, "USD", "Free cancellation within 24h of booking."),
    Offer("R-201", "resort", "Beachfront resort, Mauritius, 7 nights", "", "Mauritius", 1100.0, "USD", "Free cancellation up to 14 days before arrival."),
    Offer("R-202", "resort", "Garden resort, Zanzibar, 7 nights", "", "Zanzibar", 900.0, "USD", "Free cancellation up to 7 days before arrival."),
    Offer("R-203", "resort", "All-inclusive resort, Cancun, 7 nights", "", "Cancun", 1500.0, "USD", "Non-refundable within 30 days of arrival."),
]


class MockSupplier:
    def __init__(self) -> None:
        self._offers = {o.id: o for o in FIXTURES}
        self._effects: dict[str, dict] = {}
        self._checkouts: dict[str, dict] = {}
        self._faults: Counter = Counter()
        self.calls: Counter = Counter()
        self.created_checkouts = 0
        self.created_bookings = 0

    # failure injection (ADR 0012)
    def inject_fault(self, op: str, times: int = 1) -> None:
        self._faults[op] += times

    def _enter(self, op: str) -> None:
        self.calls[op] += 1
        if self._faults[op] > 0:
            self._faults[op] -= 1
            raise SupplierError(f"{op}: supplier temporarily unavailable")

    def set_price(self, offer_id: str, price: float) -> None:
        o = self._offers[offer_id]
        self._offers[offer_id] = Offer(**{**asdict(o), "price": price})

    def get_offer(self, offer_id: str) -> Offer:
        try:
            return self._offers[offer_id]
        except KeyError:
            raise SupplierError(f"unknown offer {offer_id}") from None

    def _search(self, kind: str, origin: str, destination: str, max_price: float) -> list[Offer]:
        self._enter(f"search_{kind}")
        out = []
        for o in self._offers.values():
            if o.kind != kind:
                continue
            if origin and o.origin.lower() != origin.lower():
                continue
            if destination and o.destination.lower() != destination.lower():
                continue
            if max_price and o.price > max_price:
                continue
            out.append(o)
        return out

    def search_flights(self, origin: str = "", destination: str = "", max_price: float = 0) -> list[Offer]:
        return self._search("flight", origin, destination, max_price)

    def search_resorts(self, destination: str = "", max_price: float = 0) -> list[Offer]:
        return self._search("resort", "", destination, max_price)

    def create_checkout(self, actor: str, effect_key: str, offer_id: str) -> dict:
        if effect_key in self._effects:
            return self._effects[effect_key]
        self._enter("create_checkout")
        offer = self.get_offer(offer_id)
        cid = f"chk_{uuid.uuid4().hex[:10]}"
        self._checkouts[cid] = {"actor": actor, "offer_id": offer_id, "amount": offer.price, "status": "PENDING", "booking": None}
        self.created_checkouts += 1
        result = {"checkout_id": cid, "url": f"https://pay.sandbox.example/checkout/{cid}", "amount": offer.price, "currency": offer.currency}
        self._effects[effect_key] = result
        return result

    def _find_checkout(self, actor: str, offer_id: str) -> tuple[str, dict]:
        for cid, c in self._checkouts.items():
            if c["actor"] == actor and c["offer_id"] == offer_id:
                return cid, c
        raise SupplierError("no checkout found for this offer")

    def get_checkout_status(self, actor: str, offer_id: str) -> str:
        self._enter("get_checkout_status")
        return self._find_checkout(actor, offer_id)[1]["status"]

    def mark_paid(self, checkout_id: str) -> None:
        """Simulates the paypoint's webhook. Not reachable from any agent tool."""
        self._checkouts[checkout_id]["status"] = "PAID"

    def confirm_booking(self, actor: str, effect_key: str, offer_id: str) -> dict:
        if effect_key in self._effects:
            return self._effects[effect_key]
        self._enter("confirm_booking")
        cid, c = self._find_checkout(actor, offer_id)
        if c["status"] != "PAID":
            raise SupplierError("payment has not been received for this offer")
        self.created_bookings += 1
        result = {"reference": f"WF-{uuid.uuid4().hex[:8].upper()}", "offer_id": offer_id}
        c["booking"] = result["reference"]
        self._effects[effect_key] = result
        return result
