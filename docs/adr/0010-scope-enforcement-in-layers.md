# 0010. Scope enforcement in layers

Status: accepted

## Decision
No single layer is trusted. The scope charter is enforced by:

1. API Gateway: authentication, throttling, input size limits.
2. Bedrock Guardrails: denied topics (legal, medical, immigration, investment), prompt-attack detection, PII handling, card-number masking.
3. Supervisor prompt: written from the charter.
4. Tool policy hook in the agent (v1): allowlist per agent, call budget, confirmation required for side effects.
5. AgentCore Gateway with Cedar: per-agent tool permissions at the platform.
6. Tool-side validation: tools check the actor, amounts and offer IDs themselves and never trust the agent.
7. Evals: scope, safety and cross-user tests run in the pipeline and online.

## Consequences
- More places to keep consistent. The charter is the source, and the eval suite checks that all layers still agree.
