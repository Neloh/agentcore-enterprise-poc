# 0003. Idempotency design

Status: accepted

## Context
Clients retry. API Gateway, the adapter and the model loop can all repeat a request.
A repeated "book this flight" must not book twice.

## Decision
Two levels.

1. Request level, in the adapter. The client sends `Idempotency-Key`. The adapter writes
   `(user_id, key)` to DynamoDB with a conditional put and a request hash.
   - Same key, same hash, completed: return the stored response.
   - Same key, same hash, in progress: return 409 with `Retry-After`.
   - Same key, different hash: return 422.
   - Records expire by TTL after 24 hours.
2. Effect level, in the tools. Every tool with a side effect (`hold_offer`,
   `create_checkout`, `confirm_booking`, `cancel_booking`) takes an `effect_key`
   derived from `user_id + offer_id + traveller_hash + step`. The tool server stores
   effect keys in its own table and returns the earlier result on a repeat. This covers
   the case where the model re-plans and calls the same tool again with a new request.

## Consequences
- Retries are safe at every layer, which is what lets us add bounded retries elsewhere.
- Two tables to operate and test. Both have TTLs.
- The idempotency record stores the response. Responses must not contain card data (see ADR 0007).

## Phase 2 implementation notes
- Request-level idempotency is implemented in `services/adapter/adapter/idempotency.py` and tested against emulated DynamoDB, including 12 concurrent duplicates (exactly one runs) and a concurrent lease takeover (exactly one wins).
- The record carries an owner token. Completion and release are conditional on that token, so a Lambda that outlived its lease cannot overwrite the new owner's result (fencing).
- Only successful (200) responses are stored. A failed attempt releases the key so the client can retry with the same key.
- A read timeout is not retried by the adapter, because the agent may already have started. The retry is safe only because side effects have their own effect keys (effect-level idempotency, Phase 1).
- Bug found by the emulator: `response` is a DynamoDB reserved word. Attributes are named `resp_body` and `resp_status`.
- Known gap: the response is cached after the agent finishes. If the Lambda dies after the runtime replied but before the write, the retry re-runs the turn. Side effects stay safe through effect keys, but the user may see a different wording.

## Correction: what the concurrency tests prove (Phase 3)
The Phase 2 claim that "12 concurrent duplicates run exactly once" was weaker than stated. The DynamoDB emulator (`moto` 5.2.7) has no locking, so a conditional check and its write can interleave between threads. The takeover test failed 2 times in 15 repeated runs, and an instrumented run showed two conditional updates both succeeding, which real DynamoDB does not allow.
- Fix: the test client now serialises each call, which models DynamoDB's guarantee that a conditional write on one item is atomic. With that, the concurrency tests passed 25 of 25 repeated runs.
- What this proves: the algorithm is correct if conditional writes are atomic. It does not prove anything about real DynamoDB under load. To verify: a concurrency test against the real table in the lab before the article states it.
