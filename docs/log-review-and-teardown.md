# Log review and teardown (end of the first hosted test)

Lab account, us-east-1, 18 December 2026. Reviewed before deleting the runtime and hosting, using
CloudWatch Logs Insights and CloudTrail `LookupEvents` (management events, last ~5 hours, sampled
50 per service).

## CloudWatch Logs

Adapter Lambdas (`/aws/lambda/wayfarer-{prod,dev}-adapter`, 30-day retention):

| Environment | Outcome | Count | Avg latency | Max latency |
|---|---|---|---|---|
| prod | ok (200) | 19 | 5.1 s | 12.7 s |
| prod | idempotent replay (200) | 1 | 6 ms | |
| prod | key reused with a different body (422) | 1 | 4 ms | |
| dev | none | 0 | | |

No errors, tracebacks or Lambda timeouts. The longest turn (12.7 s) is well inside the 28-second
Lambda timeout, but it is close enough to the 29-second API Gateway limit to keep watching. The
dev site was reached in the browser, but no chat was sent through it.

Runtime logs (`/aws/bedrock-agentcore/runtimes/wayfarer_agent-1EuF0052pi-{live,staging}`):
- No ERROR lines and no tracebacks on either endpoint.
- live, tool calls: supervisor->search_agent 12, search->search_flights 8, supervisor->profile_agent 8, profile->remember_preference 8, profile->get_profile 2, search->search_resorts 2. None blocked.
- live: the harness corrected an unsupported "I saved that" claim **4 times**. The safeguard worked, but the model still makes the claim sometimes. Add these conversations to the eval set once the transcripts are reviewed.
- Expected warnings at each session start: the knowledge mount and workspace mount are absent (public mode, step 1b not done), and OpenTelemetry instrumentation is applied twice. Both are noise to fix, not faults.
- staging traffic was the eval runs (one microVM per eval session, so per-session start-up warnings repeat).

## CloudTrail

- Bedrock: 45 `ConverseStream` calls from the live runtime's microVM role, no errors.
- AgentCore: `GetWorkloadAccessTokenForUserId` 19 times, called by the service on behalf of the runtime. This is AgentCore consuming the runtime user ID header (see ADR 0014). No errors.
- ECR: image pulls by AgentCore for each version, no errors.
- Cognito managed login: 6 `login_POST` events, 5 returned 400, including both attempts on the dev pool. These match a first sign-in with a temporary password (two pools, two similar emails). The final prod attempt succeeded. No other failures.
- IAM: 2 denied `iam:CreateServiceLinkedRole` calls at the times the two API stacks deployed. Both stacks completed, so the role either existed already or was not needed. Worth knowing if the stack is deployed with a narrower role.
- Other callers seen on these resources: AWS Config, Resource Explorer, and a lab clean-up Lambda reading resources. None changed Wayfarer resources.

Limits: `InvokeAgentRuntime` and model content are not in management events. No data-event selectors were added for this test.

## Teardown

Deleted:
- Hosting stack `wayfarer-hosting`: CloudFront distribution, origin access control, response headers policy, the site bucket (10 object versions) and the artifacts bucket (1 object).
- AgentCore runtime `wayfarer_agent-1EuF0052pi` with its `live` and `staging` endpoints, and its SSM release parameters.
- ECR images and repository `wayfarer/agent`.

Kept, as requested:
- VPC `emr-vpc-2` and everything in it (nothing of Wayfarer was deployed there).
- IAM roles and permissions, including the runtime execution role.
- Stacks `wayfarer-api-prod` and `wayfarer-api-dev` (Cognito, API Gateway, adapter Lambda, idempotency table). Pay per use, so no idle cost, but without the runtime they can only return errors.
- Stack `wayfarer-runtime` resources other than ECR: AgentCore Memory `wayfarer_agent_memory-LI8HAfEbZs` and the execution role. The memory holds test conversations and extracted preferences, including the tester's chosen name.
- Stack `wayfarer-guardrail`: no idle cost.
- Runtime log groups with no retention set. Small, but they never expire until a retention policy is added.

Note: the ECR repository was deleted outside CloudFormation, so `wayfarer-runtime` has drift on that resource.
