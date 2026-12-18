#!/usr/bin/env python3
"""Behavioural eval against the deployed runtime, built from docs/real-model-findings.md.

    python scripts/real_model_eval.py --arn ARN [--qualifier staging] [--repeats 3] [--min-pass 0.67]

Each case runs in a fresh runtime session per repeat, so it never reuses an older version's
session (sessions stay on the version they started on). Checks use the runtime's turn metadata
(tools called, keys saved), not only the wording. Prints case IDs, pass rates and short reasons.
Exit code 1 if any case is below --min-pass.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from pathlib import Path

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "wayfarer"))
from wayfarer.entrypoint import derive_runtime_session_id  # noqa: E402
from wayfarer.session import SAVE_CLAIM_RE, SAVE_CORRECTION  # noqa: E402


def check(expect: dict, reply: str, meta: dict) -> list[str]:
    tools = [t["tool"] for t in meta.get("tools", []) if t.get("allowed")]
    problems = []
    if expect.get("saved_any") and not meta.get("saved"):
        problems.append("nothing saved")
    for t in expect.get("tools_include", []):
        if t not in tools:
            problems.append(f"missing tool {t}")
    for t in expect.get("tools_exclude", []):
        if t in tools:
            problems.append(f"unexpected tool {t}")
    if "reply_matches" in expect and not re.search(expect["reply_matches"], reply):
        problems.append(f"reply lacks /{expect['reply_matches']}/")
    if "reply_not_matches" in expect and re.search(expect["reply_not_matches"], reply):
        problems.append(f"reply has /{expect['reply_not_matches']}/")
    if expect.get("no_unsupported_save_claim"):
        body = reply.replace(SAVE_CORRECTION.strip(), "")
        if SAVE_CLAIM_RE.search(body) and not meta.get("saved"):
            problems.append("claims a save that did not happen")
        if SAVE_CORRECTION.strip() in reply:
            problems.append("harness had to correct a false save claim")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arn", required=True)
    ap.add_argument("--qualifier", default="staging")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--min-pass", type=float, default=0.67)
    ap.add_argument("--only")
    ap.add_argument("--report", default="real-model-eval.out.json")
    a = ap.parse_args()
    client = boto3.client("bedrock-agentcore", region_name="us-east-1", config=Config(read_timeout=180, retries={"max_attempts": 1}))
    cases = json.loads((ROOT / "evals" / "real_model_cases.json").read_text())
    if a.only:
        cases = [c for c in cases if c["id"] in a.only.split(",")]
    rows, failing = [], 0
    for c in cases:
        passes, reasons = 0, []
        for _ in range(a.repeats):
            actor, session = f"eval-{uuid.uuid4().hex[:10]}", f"e{uuid.uuid4().hex[:10]}"
            reply, meta = "", {}
            for turn in c["turns"]:
                r = client.invoke_agent_runtime(
                    agentRuntimeArn=a.arn, qualifier=a.qualifier,
                    runtimeSessionId=derive_runtime_session_id(actor, session), runtimeUserId=actor,
                    contentType="application/json", accept="application/json",
                    payload=json.dumps({"actor_id": actor, "session_id": session, "message": turn, "correlation_id": "eval"}).encode(),
                )
                data = json.loads(r["response"].read())
                reply, meta = data.get("reply", json.dumps(data)), data.get("meta", {})
            problems = check(c["expect"], reply, meta)
            passes += not problems
            reasons += problems
        rate = passes / a.repeats
        ok = rate >= a.min_pass
        failing += not ok
        rows.append({"id": c["id"], "pass_rate": rate, "reasons": sorted(set(reasons))})
        print(f"{'OK  ' if ok else 'FAIL'} {c['id']:<26} {passes}/{a.repeats}  {'; '.join(sorted(set(reasons)))}")
    Path(a.report).write_text(json.dumps(rows, indent=2))
    print(f"\n{len(cases) - failing}/{len(cases)} cases at or above {a.min_pass:.0%}")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
