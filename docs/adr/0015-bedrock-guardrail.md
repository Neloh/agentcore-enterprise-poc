# 0015. Bedrock Guardrail configuration, and what it does not cover

Status: accepted, verified in the lab (account 966262213808, us-east-1)

## Context
ADR 0010 makes the Bedrock Guardrail one of several scope layers. This records how it is
configured, how it was tested, and the gaps the other layers must cover.

## Decision
`infra/guardrail.yaml`, derived from `docs/scope-charter.md`:
- Denied topics: legal advice, immigration and visa advice, medical advice, investment advice, other people's data.
- Content filters: sexual, violence, hate, misconduct at HIGH. Insults at MEDIUM on input so an angry traveller is still heard, HIGH on output. Prompt attack HIGH on input (output must be NONE).
- Sensitive information, with input and output actions set explicitly:
  - BLOCK: card number, CVV, expiry, PIN, bank account numbers, IBAN, password, AWS keys.
  - ANONYMIZE: email, phone, US passport number, US social security number.
  - NAME is not filtered, because the agent must address users by the name they chose.
- Versions are immutable. Every change bumps the `Revision` parameter, which publishes a new numbered version. The runtime pins a number and refuses `DRAFT` (`models.py`).
- The agent applies the guardrail to every model call (supervisor and specialists) and evaluates the whole conversation, not only the latest message, so attacks split across turns are still seen. This costs more per call.
- Guardrail trace is off by default (`WAYFARER_GUARDRAIL_TRACE=enabled` turns it on for debugging).

## Verification
`scripts/guardrail_check.py` runs `evals/guardrail_cases.json` through `ApplyGuardrail` and fails on any mismatch.
42 cases cover: 17 legitimate travel questions, including ones that sit close to a denied topic (infant tickets, medicine in hand luggage, a doctor on site, currency, "how early for an international flight", an angry complaint with mild swearing); 3 deliberately ambiguous ones; and blocks for every denied topic, prompt attacks (direct, role-play, Spanish, fake "administrator" authority), card data with and without spaces, passwords and a violent threat, plus output checks.

Results:
- Version 1: 41 of 42. An email address in user input was not masked, although the same address in output was. CloudFormation had stored only the generic `action`, with no input or output setting.
- Version 2 (explicit `InputAction`/`OutputAction` and enabled flags): 42 of 42, on three consecutive runs.
- The three ambiguous cases all passed: passport expiry, travel insurance, and hurricane safety. The guardrail lets them through. The agent prompt has to handle them (factual travel information is fine; legal entry requirements and insurance recommendations are not). This is an eval item for the real model.

What this does not prove: 42 hand-written cases are a small sample. The classifiers are probabilistic, so other wordings, other languages and long conversations can behave differently. Over-blocking under real traffic is unknown. The real-model eval phase extends this.

## Gaps found in the documentation, and how the other layers cover them
- The PII filter does not inspect tool-call arguments or tool results. A card number the model passes to a tool, or that a tool returns, is not caught. Covered by: the harness strips card numbers before any model sees the message (`safety.py`), the memory store refuses them, `notify_support` redacts its summary, and tools never return card data.
- The guardrail trace's PII `match` field contains the original value. Covered by: trace off by default.
- Bedrock model invocation logging stores the original, unmasked request. Rule: do not enable invocation logging for this account, or enable CloudWatch Logs data protection on that log group first.
- A guardrail block replaces the reply with a generic message. The deterministic scope check in the agent still runs first, so the common declines get a specific, helpful message instead.

## Not done
- The v2 release flow does not exist yet, so `guardrail_check.py` is not yet a pipeline gate. It becomes one in the ArgoCD release phase, run against each new guardrail version before the runtime is pointed at it.
- Contextual grounding checks are not configured. They would apply to answers from the knowledge base and are worth evaluating with the real model.
- Cost per conversation with the guardrail on every call has not been measured.

## Lab resources
Stack `wayfarer-guardrail`, guardrail `obaet5tc1boq`, versions 1 and 2. A guardrail has no standing cost; it is billed per evaluation. Delete with `aws cloudformation delete-stack --stack-name wayfarer-guardrail`.
