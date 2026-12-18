"""Model selection. 'stub' for offline tests, 'bedrock' for AWS.

The Bedrock path fails closed: it refuses to build a model without a guardrail unless
WAYFARER_ALLOW_NO_GUARDRAIL=true is set on purpose (for example, to measure the guardrail's
effect in an eval). The guardrail is applied to every model call, supervisor and specialists.
The Bedrock path is not exercised by unit tests against AWS.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from strands.models import BedrockModel
from strands.models.model import Model

from .agents import default_model_factory

DEFAULT_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
# Keep in step with BlockedOutputsMessaging in infra/guardrail.yaml.
BLOCKED_OUTPUT = "Sorry, I can't share that. I can help you find flights and resorts, compare options and book a trip."
BLOCKED_INPUT = "Sorry, I can't help with that. I can help you find flights and resorts, compare options and book a trip."


class GuardrailNotConfigured(RuntimeError):
    pass


def guardrail_kwargs(env: dict[str, str]) -> dict:
    gid, gver = env.get("GUARDRAIL_ID"), env.get("GUARDRAIL_VERSION")
    if not (gid and gver):
        if env.get("WAYFARER_ALLOW_NO_GUARDRAIL") == "true":
            return {}
        raise GuardrailNotConfigured("GUARDRAIL_ID and GUARDRAIL_VERSION are required when MODEL_PROVIDER=bedrock")
    if gver == "DRAFT":
        raise GuardrailNotConfigured("Use a numbered guardrail version, not DRAFT, so a release pins its guardrail")
    return {
        "guardrail_id": gid,
        "guardrail_version": gver,
        # Trace is off by default: the trace's PII "match" field carries the original value (for
        # example a blocked card number), which would then reach our traces and logs.
        "guardrail_trace": "enabled" if env.get("WAYFARER_GUARDRAIL_TRACE") == "enabled" else "disabled",
        # Evaluate the whole conversation, including tool results, on every call. Cheaper option
        # guardrail_latest_message=True would miss attacks split across turns or hidden in tool output.
        "guardrail_latest_message": False,
        "guardrail_redact_input": True,
        "guardrail_redact_input_message": BLOCKED_INPUT,
        "guardrail_redact_output": True,
        "guardrail_redact_output_message": BLOCKED_OUTPUT,
    }


def make_model_factory(env: dict[str, str] | None = None) -> Callable[[str], Model]:
    env = dict(os.environ if env is None else env)
    if env.get("MODEL_PROVIDER", "stub") != "bedrock":
        return default_model_factory
    kwargs = guardrail_kwargs(env)  # raises before any model is built
    model_id = env.get("MODEL_ID", DEFAULT_MODEL)
    region = env.get("AWS_REGION", "us-east-1")
    return lambda role: BedrockModel(model_id=model_id, region_name=region, **kwargs)
