"""Model selection. 'stub' for offline tests, 'bedrock' for AWS (guardrail attached when configured).

The Bedrock path is not exercised by unit tests and has not been run against AWS yet.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from strands.models import BedrockModel
from strands.models.model import Model

from .agents import default_model_factory

DEFAULT_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


def make_model_factory(env: dict[str, str] | None = None) -> Callable[[str], Model]:
    env = dict(os.environ if env is None else env)
    if env.get("MODEL_PROVIDER", "stub") != "bedrock":
        return default_model_factory
    kwargs: dict = {}
    if env.get("GUARDRAIL_ID") and env.get("GUARDRAIL_VERSION"):
        kwargs.update(
            guardrail_id=env["GUARDRAIL_ID"],
            guardrail_version=env["GUARDRAIL_VERSION"],
            guardrail_trace="enabled",
            guardrail_redact_output=True,
            guardrail_redact_output_message="Sorry, I can't help with that request.",
        )
    return lambda role: BedrockModel(model_id=env.get("MODEL_ID", DEFAULT_MODEL), region_name=env.get("AWS_REGION", "us-east-1"), **kwargs)
