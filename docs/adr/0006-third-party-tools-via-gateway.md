# 0006. Third-party tools through AgentCore Gateway, Slack first

Status: accepted

## Context
The agent needs to reach outside systems (Slack now, possibly Gmail or Discord later)
without holding their credentials or having unlimited reach.

## Decision
- Third-party tools are MCP targets behind AgentCore Gateway. Outbound OAuth is held by AgentCore Identity. The agent code never sees tokens.
- Slack is the first target: one tool, `notify_support(summary, correlation_id)`, posting to one channel.
- Cedar policy per agent: only the Care agent may call `notify_support`.
- Message content is limited to a summary and the correlation ID. No payment data, no full transcripts.
- Gmail and Discord are deferred. Gmail would only send to the user's verified address and only after the user confirms.

## To verify
- Which Slack MCP server to use, and whether it can be restricted to one channel. If not, we wrap Slack's incoming webhook in our own small MCP tool, which is simpler and narrower.

## Consequences
- Adding a tool means adding a Gateway target and a policy, not changing agent code.
- Gateway adds a hop and a dependency. Support handoff must degrade gracefully: if Slack is down, tell the user, and log the handoff for retry.
