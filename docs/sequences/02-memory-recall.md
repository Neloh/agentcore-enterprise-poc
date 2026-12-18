# Returning user: memory recall and addressing

Covers ADR 0008.

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser
    participant A as Adapter
    participant S as Supervisor
    participant PR as Profile agent
    participant M as AgentCore Memory

    U->>A: chat "hi, planning a trip" (JWT)
    A->>A: actor = JWT subject (never from the body)
    A->>S: invoke (actor, session, C)
    S->>PR: load profile
    PR->>M: retrieve /users/{actor}/preferences and facts
    alt memory available
        M-->>PR: name "Thandi", form of address, home city, window seat, vegetarian
        PR-->>S: profile summary
        S-->>U: greets by chosen name, offers to continue from last preferences
    else memory unavailable or times out
        PR-->>S: no profile (degraded)
        S-->>U: greets generically, says it cannot reach saved preferences right now
    end
    U->>S: "I prefer aisle seats now"
    S->>PR: update preference
    PR->>M: write event (long-term strategy extracts the change)
    S-->>U: confirms what it will remember
```

A cross-user read is blocked by taking the actor from the token and by policy on the
namespace. An eval and a unit test cover it.
