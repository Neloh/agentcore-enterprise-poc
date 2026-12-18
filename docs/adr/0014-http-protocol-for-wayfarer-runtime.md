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

## Limit of the actor check
When a runtime is called with SigV4, the user ID header is whatever the caller sends. It is not checked by an identity provider. The entrypoint's comparison of `actor_id` in the payload with the header, and of the runtime session ID with the value derived from the actor, catches bugs and a tampered payload. It does not protect against a compromised adapter role, because that role can set all of them consistently. The real control is IAM: only the adapter role may invoke the runtime. If a stronger guarantee is needed, the runtime can use JWT inbound auth, where the user is the validated `sub`. That is a possible later change, not built.

## Lab finding: the runtime user ID header does not reach the container
First request to the deployed runtime (lab, us-east-1): the container received only `x-amzn-bedrock-agentcore-runtime-session-id` and `x-amzn-bedrock-agentcore-runtime-workload-accesstoken`. The `X-Amzn-Bedrock-AgentCore-Runtime-User-Id` header that the adapter sends is consumed by AgentCore to issue the workload access token for that user. It is not forwarded. Separately, the Python SDK's `context.request_headers` drops all `x-amzn-*` headers, so the app reads the raw request headers.

Consequence: the entrypoint's "payload actor equals user header" check rejected every request. It is now applied only when the header is present (callers that send it directly, such as the local UI). In AWS, a request is bound to a user by:
1. IAM: only the adapter's role may invoke the runtime.
2. The session binding: the runtime session ID, which is forwarded, must equal the value derived from the payload's actor and session. A payload naming another user fails this check.

Neither defends against a compromised adapter role, which can set both consistently. The stronger option is JWT inbound auth on the runtime (Cognito as the identity provider): AgentCore validates the user's token, and the container reads the user from a verified token. Not built. It changes how the adapter calls the runtime (bearer token instead of SigV4).
