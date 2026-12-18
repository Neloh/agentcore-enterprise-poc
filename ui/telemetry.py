"""OpenTelemetry for the Wayfarer UI server (ADR 0004).

Enabled only when OTEL_EXPORTER_OTLP_ENDPOINT is set (the cluster sets it). Then:
- Strands agent, model and tool spans plus one request span go to the collector, then Jaeger.
- Counters go to the collector, then Prometheus: requests by route and status, tool calls by agent,
  tool and decision.
Privacy rules:
- Message content on spans is redacted. setup() sets OTEL_SEMCONV_STABILITY_OPT_IN to
  "gen_ai_unredacted_attributes=" (an empty allowlist), unless the operator set it on purpose.
- No user ID, session ID or message text is ever a span attribute or metric label.
"""

from __future__ import annotations

import contextlib
import os

_enabled = False
_requests = None
_tool_calls = None
_tracer = None


def setup() -> bool:
    global _enabled, _requests, _tool_calls, _tracer
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False
    os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "gen_ai_unredacted_attributes=")
    from opentelemetry import metrics, trace
    from strands.telemetry import StrandsTelemetry

    StrandsTelemetry().setup_otlp_exporter().setup_meter(enable_otlp_exporter=True)
    meter = metrics.get_meter("wayfarer.ui")
    _requests = meter.create_counter("wayfarer_requests", description="UI API requests by route and status")
    _tool_calls = meter.create_counter("wayfarer_tool_calls", description="Tool calls by agent, tool and policy decision")
    _tracer = trace.get_tracer("wayfarer.ui")
    _enabled = True
    return True


@contextlib.contextmanager
def request_span(route: str, correlation_id: str):
    if not _enabled:
        yield None
        return
    with _tracer.start_as_current_span("wayfarer.request", attributes={"http.route": route, "wayfarer.correlation_id": correlation_id}) as span:
        yield span


def record(span, route: str, status: int, activity: list[dict]) -> None:
    if not _enabled:
        return
    span.set_attribute("http.response.status_code", status)
    span.set_attribute("wayfarer.tool_calls", len(activity))
    span.set_attribute("wayfarer.tool_calls_blocked", sum(1 for a in activity if not a["allowed"]))
    _requests.add(1, {"route": route, "status": str(status)})
    for a in activity:
        _tool_calls.add(1, {"agent": a["agent"], "tool": a["tool"], "decision": "allowed" if a["allowed"] else "blocked"})
