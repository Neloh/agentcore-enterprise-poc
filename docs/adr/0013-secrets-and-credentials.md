# 0013. Secrets and credentials handling

Status: accepted

## Context
The system touches AWS credentials, a Slack token, payment sandbox keys and a GitHub
connection. None of these may appear in Git, in images, in logs, in traces, in
memory records or in agent prompts.

## Decision
1. Source of truth is AWS Secrets Manager, in us-east-1, one secret per integration
   (Slack, each payment sandbox adapter). Nothing is read from a `.env` file in any deployed path.
2. AWS runtime access uses IAM roles, not keys.
   - AgentCore runtimes and the adapter Lambda use their execution roles.
   - Each role may read only its own secrets (resource-scoped `secretsmanager:GetSecretValue`).
3. Third-party OAuth tokens (Slack) are held by AgentCore Identity and used by AgentCore
   Gateway. Agent and tool code never see them (ADR 0006).
4. The local kind cluster has no IAM role. ArgoCD's PostSync Job gets short-lived
   credentials for a narrow role (update runtime endpoints only), obtained by the
   operator at run time. Secrets reach the cluster through External Secrets Operator
   reading Secrets Manager, so no secret value is committed or hand-written into a manifest.
   To verify: the exact local credential flow, and that the role's session lifetime
   covers a promote plus bake.
5. Git protection.
   - `.gitignore` blocks `.env*`, keys, `kubeconfig*`, `secrets*.yaml`.
   - A secret scanner (gitleaks) runs as a pre-commit hook and as a CI step. It is added in Phase 5.
   - Config files in Git hold secret names and ARNs, never values.
6. Runtime hygiene.
   - Logs and traces redact `Authorization`, tokens and card-number patterns.
   - The guardrail masks card numbers in user input (ADR 0007).
   - The agent has no tool that reads Secrets Manager.
7. Rotation and blast radius. Sandbox keys only in v2. Every secret has an owner note and a rotation step in the runbook.

## Consequences
- Local development needs an AWS login to reach real secrets. Offline tests use the stub model and fake values that are obviously fake.
- External Secrets Operator is one more component on the kind cluster.
- A scanner can miss things, so it is a second line behind never putting values in files.
