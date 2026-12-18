# 0002. API Gateway plus a thin adapter for routing

Status: accepted

## Context
Callers need a stable public API with authentication, throttling and validation.
AgentCore Runtime is invoked with a SigV4-signed `InvokeAgentRuntime` call. Browsers
cannot and should not sign requests with AWS credentials.

## Options
1. Browser calls AgentCore directly with temporary credentials.
2. API Gateway in front, with a Lambda adapter that signs and invokes the runtime.
3. API Gateway with a direct AWS service integration to AgentCore.

## Decision
Option 2. API Gateway (REST API) provides the Cognito JWT authorizer, request
validation, throttling and usage plans. A Lambda adapter checks idempotency, adds the
correlation ID, resolves the user's runtime session ID, and invokes the runtime pinned to the
`live` endpoint qualifier.

## Consequences
- The adapter is the single place for idempotency, correlation IDs and retries.
- One more hop adds latency. The platform routing cost inside AgentCore is separate and not something we can change.
- Streaming responses to the browser need care. API Gateway response streaming support must be checked. To verify: if it is not usable, the chat UI polls or uses a Lambda function URL for the streaming path.
- Routes: `POST /v1/chat`, `GET /v1/memory`, `DELETE /v1/memory`, `GET /v1/health`.

## Phase 2 implementation notes
- Built in `services/adapter/` and `infra/api.yaml`. 97 tests pass offline, with DynamoDB emulated by `moto`.
- The actor is read only from the Cognito token claims (`sub`). A body field such as `actor_id` is ignored (tested).
- The runtime session ID is `wf-` plus a hash of actor and client session ID, so a client-chosen session ID can never address another user's session (tested).
- API Gateway validates the body schema and requires the `Idempotency-Key` header before Lambda runs. The adapter validates again, because it must not rely on one layer.
- Throttling is set per stage (default 10 requests/s, burst 20). Lambda reserved concurrency is optional and caps the load that reaches the runtime.
- Limit: a REST API integration times out at 29 seconds by default, so the Lambda timeout is 28 seconds. A long multi-agent turn can exceed that. Options if it does: an async submit-and-poll route, or a quota increase. Not decided. Recorded as an open item.
- Not done: API Gateway access logs, because they need an account-level CloudWatch role setting that changes the whole account. Stage metrics and Lambda structured logs are on. WAF is not attached.
- Cognito: admin-created users only, MFA optional, SRP flow. Sign-up and federation are out of scope for v2.
- To verify in the lab: the IAM resource ARN form for `InvokeAgentRuntime` (the runtime ARN and `runtime-endpoint/*` are both allowed, v1 scoped by `runtime/<name>-*`), and the exact error codes the service returns for throttling and transient faults (the mapping in `runtime.py` uses the common names).

## Correction after reading the API reference (Phase 3)
Sending the user ID (`runtimeUserId`, header `X-Amzn-Bedrock-AgentCore-Runtime-User-Id`) requires permission for both `bedrock-agentcore:InvokeAgentRuntime` and `bedrock-agentcore:InvokeAgentRuntimeForUser`. The Phase 2 template granted only the first, so the call would have been denied. `infra/api.yaml` now grants both. Not yet exercised against the real service.
