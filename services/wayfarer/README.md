# wayfarer (v2 agent package)

Supervisor plus five specialist Strands agents, with the safety harness around them.
See `docs/` at the repo root for the design.

## Status
Runs offline against a scripted stub model. The stub tests the harness (scope check,
per-agent tool permissions, confirm-before-effect, per-user memory, idempotent side
effects, actor and session binding). It says nothing about how the real model behaves.
That is tested against Bedrock in the evaluation phase.

| Piece | State |
|---|---|
| Agents, policy, confirmation gate, mock supplier | built, tested |
| Knowledge graph (`knowledge.py`) | built, tested |
| AgentCore memory store with forget-me (`agentcore_memory.py`) | built, tested against a fake that validates call shapes; API behaviour confirmed in the lab, store itself not run against AWS |
| Runtime entrypoint (`entrypoint.py`, `app.py`) | built, tested |
| Bedrock model with guardrail (`models.py`) | written, not run against AWS |
| Dockerfile | written, not built |
| HTTP routes for memory list and forget in the adapter | not built |
| Cedar policies, guardrail resource, payment adapters, Slack, telemetry | not built |
