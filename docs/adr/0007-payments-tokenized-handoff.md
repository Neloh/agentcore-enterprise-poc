# 0007. Payments by tokenized hand-off

Status: accepted

## Context
Users pay through different paypoints. The agent must not become a place where card
data flows or is stored, and must not limit which payment methods a user can use.

## Decision
- A `PaymentAdapter` interface with `create_checkout(offer, amount, effect_key) -> {checkout_url, checkout_id}` and `get_status(checkout_id)`.
- Each paypoint (card, wallet, bank transfer) is an adapter. v2 ships sandbox adapters only.
- The user pays on the paypoint's hosted page. The agent sees only the checkout ID and status.
- The Payments agent is the only agent allowed to call checkout tools (Cedar).
- Booking is confirmed only after the user's explicit confirmation and a paid status.
- The guardrail masks card-number patterns in user input, and the agent tells the user to use the link instead.

## Consequences
- Adding a paypoint means writing an adapter, not changing agents.
- The agent cannot "gather card details from several paypoints" itself. It gathers checkout statuses. This is deliberate.
- Failure after payment but before confirmation is handled by the saga: retry confirm, else refund through the adapter and tell the user.
