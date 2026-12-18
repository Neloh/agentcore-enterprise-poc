# 0014. HTTP protocol for the wayfarer runtime, not A2A (for now)

Status: accepted, revisit if specialists are split out

## Context
v1 served its agent over A2A. ADR 0001 said the agent interface should stay A2A-shaped.
In v2 the only caller of the runtime is the adapter, and specialists are modules in
the same process.

## Decision
The wayfarer runtime uses the HTTP protocol (`/invocations`, `/ping`). The adapter sends
JSON `{actor_id, session_id, correlation_id, message}` and expects `{reply}`.
A2A returns when a specialist becomes its own runtime, because that is where an
agent-to-agent protocol earns its cost.

## Consequences
- Simpler entrypoint and no JSON-RPC layer between the adapter and the agent.
- The runtime trusts `actor_id` in the payload. That is acceptable only because IAM lets nothing but the adapter role invoke the runtime. The adapter also sends `runtimeUserId`. The runtime must reject calls where the two differ (to be built and tested in the entrypoint phase).
- The A2A agent card and discoverability are not available. Nothing needs them yet.
