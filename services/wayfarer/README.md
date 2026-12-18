# wayfarer (v2 agent package)

Supervisor plus five specialist Strands agents, with the safety harness around them.
See `docs/` at the repo root for the design.

Phase 1 status: everything runs offline against a scripted stub model. The stub tests the
harness (scope check, per-agent tool permissions, confirm-before-effect, per-user memory,
idempotent side effects). It says nothing about how the real model behaves. That is
tested against Bedrock in the evaluation phase.

Not built yet: HTTP/A2A entrypoint, AgentCore Memory, EFS mounts, knowledge graph,
MCP tool server, Slack, telemetry.
