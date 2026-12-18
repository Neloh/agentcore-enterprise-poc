# 0005. ArgoCD on kind, with a runtime release manifest

Status: accepted

## Context
We want GitHub commits tracked and the deployed state tied to Git. ArgoCD syncs
Kubernetes resources. AgentCore runtimes are not Kubernetes resources.

## Options
1. Skip ArgoCD, use CodePipeline for everything (v1 approach).
2. ArgoCD for Kubernetes workloads only, CodePipeline for runtimes.
3. ArgoCD for Kubernetes workloads, plus a runtime release manifest in Git applied by an ArgoCD PostSync Job.

## Decision
Option 3, on a local kind cluster.
- `deploy/gitops/apps/` holds Kubernetes manifests for the chat UI, OpenTelemetry collector, Jaeger, Prometheus and Grafana.
- `deploy/gitops/releases/live.yaml` holds the desired runtime version per endpoint (`staging`, `live`).
- A PostSync Job runs `deploy/agentcore.py promote` for whatever `live.yaml` says, using AWS credentials supplied to the cluster as a Secret that the user creates locally.
- Rollback is a `git revert` of the release manifest commit. v1's direct `rollback` command stays as the emergency path.

## Consequences
- ArgoCD shows which Git commit each part runs from, which gives us the commit tracking.
- A local cluster has no uptime guarantee. This is a demonstration of the pattern, not a production control plane. The article must say so.
- Container images are still built by CodeBuild (ARM64), and image tags are written into the manifest.
