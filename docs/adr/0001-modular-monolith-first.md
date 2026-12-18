# 0001. Modular monolith first, with MCP and A2A seams

Status: accepted

## Context
The system has a supervisor, several specialist agents, tools, an API layer and
operations tooling. It is tempting to make each a service. That multiplies deployment
and debugging cost before we know where the real boundaries are.

## Options
1. One runtime per agent, all talking A2A.
2. One agent runtime containing the supervisor and specialists as modules, plus a separate MCP tools runtime (as in v1).
3. Everything in one process, tools included.

## Decision
Option 2. The specialists are Python modules in one agent runtime. Tools stay behind
MCP in their own runtime, as in v1. Specialists talk to the supervisor through a narrow
interface that matches A2A message shapes.

## Consequences
- One deployable agent unit, one version, one rollback target.
- Tools keep their own trust boundary, which matters for payments.
- Splitting a specialist into its own A2A runtime later is a change of transport, not of design.
- Specialists share a process, so a bug in one can affect the others. The tool-call budget and per-agent timeouts limit the damage.
