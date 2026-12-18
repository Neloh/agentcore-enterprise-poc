"""Spans must not carry message text or user IDs. Runs in a subprocess so the global tracer is isolated."""

import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import json, os, sys, tempfile
    from pathlib import Path
    os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] = "gen_ai_unredacted_attributes="
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exp = InMemorySpanExporter()
    tp = TracerProvider(); tp.add_span_processor(SimpleSpanProcessor(exp)); trace.set_tracer_provider(tp)
    sys.path.insert(0, str(Path(sys.argv[1]) / "services" / "wayfarer"))
    from wayfarer.agents import Deps
    from wayfarer.memory import InMemoryMemoryStore
    from wayfarer.session import WayfarerSession
    from wayfarer.suppliers import MockSupplier
    from wayfarer.workspace import Workspace
    deps = Deps(memory=InMemoryMemoryStore(), workspace=Workspace(Path(tempfile.mkdtemp())), supplier=MockSupplier())
    s = WayfarerSession("actor-zq9", "s1", deps)
    s.chat("Please call me Zanele-Secret-Name")
    s.chat("find flights from Durban to Mauritius")
    dump = json.dumps([{"name": sp.name, "attrs": dict(sp.attributes or {}),
                        "events": [dict(e.attributes or {}) for e in sp.events]} for sp in exp.get_finished_spans()], default=str)
    print(json.dumps({"spans": len(exp.get_finished_spans()), "dump": dump}))
    '''
)


def test_spans_redact_message_content_and_ids():
    out = subprocess.run([sys.executable, "-c", SCRIPT, str(ROOT)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    import json

    data = json.loads(out.stdout.strip().splitlines()[-1])
    assert data["spans"] > 0  # agent and tool spans were produced
    assert "Zanele-Secret-Name" not in data["dump"]
    assert "Durban to Mauritius" not in data["dump"]
    assert "actor-zq9" not in data["dump"]
