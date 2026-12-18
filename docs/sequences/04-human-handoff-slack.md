# Human handoff to Slack

Covers ADR 0006 and 0010.

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant S as Supervisor
    participant C as Care agent
    participant GW as AgentCore Gateway (Cedar)
    participant SL as Slack tool (MCP target)
    participant H as Support channel

    U->>S: "this is the third time it failed, I want a person"
    S->>C: escalate (summary, correlation ID)
    C->>GW: notify_support(summary, C)
    GW->>GW: policy: Care agent may call notify_support
    GW->>SL: call with OAuth held by AgentCore Identity
    alt Slack reachable
        SL->>H: post summary and correlation ID
        SL-->>C: ok
        C-->>S: handed off
        S-->>U: a person has been notified, reference C
    else Slack unreachable
        SL--xGW: error
        C->>C: write handoff to workspace for retry
        S-->>U: could not reach support right now, saved your request, reference C
    end
```

No transcripts and no payment data are sent to Slack.
A call from any other agent is denied at the Gateway.
