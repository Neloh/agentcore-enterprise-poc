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
