# Idempotent booking with a client retry

Covers ADR 0002, 0003, 0007. The client times out and retries with the same key. The
booking happens once.

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser
    participant G as API Gateway
    participant A as Adapter (Lambda)
    participant D as DynamoDB idempotency
    participant S as Supervisor (AgentCore Runtime)
    participant P as Payments agent
    participant T as Tools (MCP runtime)
    participant PP as Paypoint (sandbox)

    U->>G: POST /v1/chat "book offer 42" (Idempotency-Key K)
    G->>G: verify JWT, throttle, validate
    G->>A: request + correlation ID C
    A->>D: conditional put (user, K, hash) = IN_PROGRESS
    D-->>A: ok (first time)
    A->>S: InvokeAgentRuntime (actor=user, session, C)
    S->>S: user confirmed price, dates, terms?
    S->>P: prepare checkout
    P->>T: create_checkout(effect_key E)
    T->>PP: create hosted checkout
    PP-->>T: checkout_id, url
    T-->>P: checkout_id, url (stored under E)
    P-->>S: link
    S-->>A: reply with payment link
    A->>D: store response, status = DONE
    A--xU: response lost (client timeout)
    U->>G: retry POST (same Idempotency-Key K)
    G->>A: request
    A->>D: conditional put fails, status DONE, same hash
    D-->>A: stored response
    A-->>U: same reply, same payment link
    Note over T: If the model re-plans and calls create_checkout again,<br/>effect key E returns the stored checkout. No second checkout.
    U->>PP: pays on hosted page
    PP-->>T: status = PAID
    S->>T: confirm_booking(effect_key E2)
    T-->>S: booking reference
    S-->>U: confirmation (via next chat turn)
```

Other branches:
- Same key while the first request is still running: 409 with `Retry-After`.
- Same key with a different body: 422.
- Paid but `confirm_booking` fails: retry with the same effect key. If it still fails, the saga refunds through the adapter and tells the user.
