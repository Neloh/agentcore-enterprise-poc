# 0004. Telemetry: OpenTelemetry, Jaeger, Prometheus, CloudWatch

Status: accepted, with items to verify

## Context
We want open-source tracing and metrics, and we also want AgentCore Evaluations, which
scores traces that live in CloudWatch.

## Decision
- Instrument with the OpenTelemetry SDK (Strands already emits GenAI spans; we add our own for adapter, tools and policy).
- Traces: export to CloudWatch/X-Ray (needed for AgentCore Evaluations) and to Jaeger, through an OpenTelemetry collector that fans out.
- Metrics: OpenTelemetry metrics to Prometheus, viewed in Grafana. Metrics: tokens in/out, model latency, tool calls, tool denials, guardrail blocks, idempotent replays, bookings started/confirmed, handoffs.
- Metric labels never include user IDs or session IDs. Those appear in traces only.
- One correlation ID is set at API Gateway and carried as span attribute and log field.

## To verify in the lab
- Whether a runtime can reach a collector that is outside AWS (the local kind cluster is not reachable from AWS). Fallback: run Jaeger for the local stack and offline tests, and use CloudWatch/X-Ray for the deployed runtime. The article must state which one was actually used.
- Whether AgentCore Evaluations needs the CloudWatch path only, or also tolerates an extra exporter.

## Consequences
- Local development gets the full Jaeger and Prometheus view without an AWS account.
- Deployed traces may live only in CloudWatch unless a reachable collector is set up.

## Local implementation and verification (Phase 5, kind cluster)
The Wayfarer UI runs in the kind cluster as the ArgoCD app `wayfarer-ui` (offline stub model). It exports to the OpenTelemetry collector, which sends traces to Jaeger and metrics to Prometheus. Grafana has both as data sources.
- Traces: Strands agent, model and tool spans, plus one `wayfarer.request` span per UI request. After a short session, Jaeger held 68 spans for service `wayfarer-ui`, covering `invoke_agent <specialist>` and `execute_tool <tool>` for every delegation and tool call.
- Message content: Strands puts prompts, replies, tool inputs and tool results on spans by default. Setting `OTEL_SEMCONV_STABILITY_OPT_IN="gen_ai_unredacted_attributes="` (an empty allowlist) replaces them with a placeholder. `ui/telemetry.py` sets it unless the operator overrides it, and the cluster manifest sets it explicitly. Tested twice: a unit test exports spans in memory and asserts the user's name, message text and actor ID are absent, and the same script with redaction off does show the name, so the test detects a leak. In the cluster, the stored traces contained none of the messages sent and no actor ID.
- Metrics: `wayfarer_requests_total` by route and status, and `wayfarer_tool_calls_total` by agent, tool and policy decision (allowed or blocked). No metric has a user or session label (checked with a Prometheus query). The collector also deletes `enduser.id` and `wayfarer.actor` from metrics as a second guard.
- Jaeger v2 serves its query API under `/api/v3` (for example `/api/v3/services`). The v1 path `/api/services` returns 404.

Findings while deploying:
- Kubernetes injects `<SERVICE>_PORT=tcp://<ip>:<port>` into pods for every Service. For a Service named `wayfarer-ui`, that overrode the app's own `WAYFARER_UI_PORT` and crash-looped the pod. Fixed with `enableServiceLinks: false` and an explicit value.
- The UI's Host check built its allowlist from the bind address, so inside the pod (bind 0.0.0.0) it rejected the browser's `127.0.0.1:8765`. Fixed to always allow only loopback names (0.1.1), rolled out by changing the image tag in Git.
- A `kubectl port-forward` follows one pod, so it has to be restarted after a rollout.

Still open:
- The deployed AgentCore runtime does not send to this collector. A runtime in AWS cannot reach a collector on a laptop. In AWS, traces go to CloudWatch and X-Ray for AgentCore Evaluations, as planned above.
- Grafana has data sources but no dashboard yet.
- Jaeger keeps traces in memory, and Prometheus keeps 2 days, both on a local cluster.
