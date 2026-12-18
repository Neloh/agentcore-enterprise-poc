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
