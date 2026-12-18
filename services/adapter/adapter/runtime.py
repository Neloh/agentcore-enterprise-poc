"""Calls the AgentCore Runtime. Errors are mapped to three kinds so the handler can decide on retries."""

from __future__ import annotations

import json
from typing import Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError

from .config import Settings


class RuntimeError_(Exception):
    pass


class RuntimeThrottled(RuntimeError_):
    """Safe to retry after a pause."""


class RuntimeUnavailable(RuntimeError_):
    """Safe to retry: the request did not reach the agent or the service reported a transient fault."""


class RuntimeTimeout(RuntimeError_):
    """The agent may have started work. Not retried here; effect-level idempotency protects side effects."""


class RuntimeRejected(RuntimeError_):
    """Configuration or permission problem. Retrying will not help."""


class RuntimeClient(Protocol):
    def invoke(self, *, actor: str, runtime_session_id: str, payload: dict, trace_parent: str) -> str: ...


_THROTTLE = {"ThrottlingException", "ThrottledException", "TooManyRequestsException"}
_TRANSIENT = {"ServiceUnavailableException", "InternalServerException", "ServiceException", "RuntimeClientError"}


class AgentCoreRuntimeClient:
    def __init__(self, settings: Settings, client=None):
        self._s = settings
        self._c = client or boto3.client(
            "bedrock-agentcore",
            config=Config(connect_timeout=3, read_timeout=24, retries={"max_attempts": 1, "mode": "standard"}),
        )

    def invoke(self, *, actor: str, runtime_session_id: str, payload: dict, trace_parent: str) -> str:
        try:
            resp = self._c.invoke_agent_runtime(
                agentRuntimeArn=self._s.runtime_arn,
                qualifier=self._s.runtime_qualifier,
                runtimeSessionId=runtime_session_id,
                runtimeUserId=actor,
                traceParent=trace_parent,
                contentType="application/json",
                accept="application/json",
                payload=json.dumps(payload).encode(),
            )
            raw = resp["response"].read(self._s.max_response_bytes + 1)
        except ClientError as err:
            code = err.response.get("Error", {}).get("Code", "")
            if code in _THROTTLE:
                raise RuntimeThrottled(code) from err
            if code in _TRANSIENT:
                raise RuntimeUnavailable(code) from err
            raise RuntimeRejected(code) from err
        except (ConnectTimeoutError, EndpointConnectionError) as err:
            raise RuntimeUnavailable(type(err).__name__) from err
        except ReadTimeoutError as err:
            raise RuntimeTimeout("read timeout") from err
        if len(raw) > self._s.max_response_bytes:
            raise RuntimeRejected("response too large")
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and "error" in data:
                raise RuntimeRejected(str((data["error"] or {}).get("code", "runtime_error")))
            reply = data["reply"] if isinstance(data, dict) else str(data)
        except (ValueError, KeyError):
            reply = raw.decode("utf-8", "replace")
        return str(reply)
