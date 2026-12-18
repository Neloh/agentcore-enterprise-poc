# 0011. Swarm with one supervisor, and the shell view

Status: accepted, with items to verify

## Decision
- The supervisor is the only agent that talks to the user. It delegates to Profile, Search, Itinerary, Payments and Care agents, which are exposed to it as tools (Strands agents-as-tools). It owns the final answer and the scope check.
- Specialists read and write task files in `/mnt/workspace/<session>/` (`plan.md`, `tasks.json`, per-agent `notes/`). This is the shared board, and it is also what a human can inspect.
- Shell view: the runtime image includes `tmux`. A script starts one tmux window per agent, each tailing that agent's log and notes. The operator attaches through the AgentCore interactive shell (`InvokeAgentRuntimeCommandShell`, WebSocket) or runs single commands through `InvokeAgentRuntimeCommand`.
- The shell is an operator tool. It is not exposed to end users, and it requires separate IAM permission.

## To verify
- Interactive shell feature availability in us-east-1 and that tmux works inside the microVM.
- That workspace files persist and are visible across the agents as expected.

## Consequences
- Agents-as-tools is simpler than peer-to-peer swarm messaging and keeps one accountable agent. The cost is that the supervisor is a bottleneck and a single point of failure for a request.
