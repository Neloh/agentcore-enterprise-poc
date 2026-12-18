"""AgentCore Runtime HTTP app (/invocations, /ping). Run with: python -m wayfarer.app"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from .agents import Deps
from .entrypoint import Entrypoint
from .knowledge import KnowledgeGraph
from .memory import InMemoryMemoryStore
from .models import make_model_factory
from .suppliers import MockSupplier
from .workspace import Workspace

logger = logging.getLogger("wayfarer.app")


def build_entrypoint() -> Entrypoint:
    memory_id = os.environ.get("MEMORY_ID")
    if memory_id:
        import boto3

        from .agentcore_memory import AgentCoreMemoryStore

        memory = AgentCoreMemoryStore(boto3.client("bedrock-agentcore"), memory_id)
    else:
        logger.warning("MEMORY_ID not set: using in-process memory that is lost on restart")
        memory = InMemoryMemoryStore()

    knowledge = None
    kdir = Path(os.environ.get("KNOWLEDGE_DIR", "/mnt/knowledge"))
    try:
        knowledge = KnowledgeGraph.load(kdir)
    except (OSError, ValueError) as e:  # missing mount must not stop startup
        logger.warning("knowledge base not loaded from %s: %s", kdir, type(e).__name__)

    wdir = Path(os.environ.get("WORKSPACE_DIR", "/mnt/workspace"))
    try:
        workspace = Workspace(wdir)
    except OSError:
        workspace = Workspace(Path(tempfile.mkdtemp(prefix="wayfarer-")))
        logger.warning("workspace %s not writable, using a temporary directory", wdir)

    deps = Deps(memory=memory, workspace=workspace, supplier=MockSupplier(), knowledge=knowledge)
    return Entrypoint(deps, make_model_factory())


app = BedrockAgentCoreApp()
_entry: Entrypoint | None = None
_logged_header_names = False


def raw_headers(context) -> dict[str, str]:
    """All request headers. The SDK's context.request_headers drops every x-amzn-* header,
    including the runtime user ID header, so read the raw request instead."""
    request = getattr(context, "request", None)
    if request is not None and getattr(request, "headers", None) is not None:
        return {k.lower(): v for k, v in request.headers.items()}
    return {k.lower(): v for k, v in (getattr(context, "request_headers", None) or {}).items()}


@app.entrypoint
def invoke(payload, context):
    global _entry, _logged_header_names
    if _entry is None:
        _entry = build_entrypoint()
    headers = raw_headers(context)
    if not _logged_header_names:  # once per process: names only, never values
        names = sorted(h for h in headers if h.startswith("x-amzn-bedrock-agentcore"))
        logger.warning("agentcore header names received: %s", names)
        _logged_header_names = True
    return _entry.handle(payload, headers, getattr(context, "session_id", "") or "")


if __name__ == "__main__":
    app.run()
