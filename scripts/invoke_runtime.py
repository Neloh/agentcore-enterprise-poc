#!/usr/bin/env python3
"""Call the deployed wayfarer runtime the way the adapter does (SigV4, runtime user ID, derived session ID).

    python scripts/invoke_runtime.py --arn ARN --actor alice --message "find flights from Durban to Mauritius"

Prints the reply JSON. The actor must be a test identity; never use a real person's ID.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import boto3
from botocore.config import Config

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "wayfarer"))
from wayfarer.entrypoint import derive_runtime_session_id  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arn", required=True)
    ap.add_argument("--qualifier", default="staging")
    ap.add_argument("--actor", required=True)
    ap.add_argument("--session", default="s1")
    ap.add_argument("--message", default="")
    ap.add_argument("--op", default="chat", choices=["chat", "memory_list", "memory_forget"])
    ap.add_argument("--header-actor", help="send a different runtime user ID header (to test the mismatch check)")
    ap.add_argument("--region", default="us-east-1")
    a = ap.parse_args()
    c = boto3.client("bedrock-agentcore", region_name=a.region, config=Config(read_timeout=120, retries={"max_attempts": 1}))
    payload = {"actor_id": a.actor, "session_id": a.session, "correlation_id": "cli-" + uuid.uuid4().hex[:8], "op": a.op}
    if a.op == "chat":
        payload["message"] = a.message
    r = c.invoke_agent_runtime(
        agentRuntimeArn=a.arn, qualifier=a.qualifier,
        runtimeSessionId=derive_runtime_session_id(a.actor, a.session),
        runtimeUserId=a.header_actor or a.actor,
        contentType="application/json", accept="application/json",
        payload=json.dumps(payload).encode(),
    )
    print(r["response"].read().decode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
