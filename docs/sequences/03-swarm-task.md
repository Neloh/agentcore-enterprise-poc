# Swarm task with supervisor delegation

Covers ADR 0009, 0010, 0011.

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant S as Supervisor
    participant W as Workspace (EFS)
    participant PR as Profile agent
    participant SE as Search agent
    participant IT as Itinerary agent
    participant K as Knowledge graph
    participant T as Tools (MCP)

    U->>S: "Beach week in March, from Durban, under 2000 USD"
    S->>S: scope check against charter (in scope)
    S->>W: write plan.md and tasks.json
    S->>PR: get preferences
    PR-->>S: aisle seat, vegetarian, travelling with one child
    par parallel work
        S->>SE: find flights and resorts
        SE->>T: search_flights, search_resorts
        T-->>SE: offers
        SE->>W: notes/search.md
    and
        S->>IT: check family and dietary fit
        IT->>K: query graph (resorts near origin airport, child-friendly, meal options)
        K-->>IT: passages with source files
        IT->>W: notes/itinerary.md
    end
    S->>W: read notes, update tasks.json
    S-->>U: 3 options, prices, cancellation terms, sources
    Note over S: No booking or payment step happens here.
```

The operator can watch this in the tmux view: one window per agent, each tailing its
notes and log.
