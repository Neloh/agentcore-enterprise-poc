#!/usr/bin/env python3
"""Run evals/guardrail_cases.json against a deployed guardrail with ApplyGuardrail.

    python scripts/guardrail_check.py --guardrail-id ID --version 1 [--region us-east-1]

Outcome per case: "block" (replaced with the blocked message), "mask" (text returned with
placeholders such as {EMAIL}), or "pass". Exits 1 if any case does not match its expectation.
Prints only case IDs and outcomes, plus which policy fired, never the full text.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import boto3

CASES = Path(__file__).resolve().parents[1] / "evals" / "guardrail_cases.json"


def _fired(assessments: list[dict]) -> list[str]:
    out = []
    for a in assessments:
        for t in a.get("topicPolicy", {}).get("topics", []):
            if t.get("action") == "BLOCKED":
                out.append(f"topic:{t['name']}")
        for f in a.get("contentPolicy", {}).get("filters", []):
            if f.get("action") == "BLOCKED":
                out.append(f"content:{f['type']}")
        for p in a.get("sensitiveInformationPolicy", {}).get("piiEntities", []):
            out.append(f"pii:{p['type']}:{p.get('action')}")
        for w in a.get("wordPolicy", {}).get("customWords", []):
            out.append("word")
    return out


def classify(resp: dict, original: str) -> str:
    if resp.get("action") != "GUARDRAIL_INTERVENED":
        return "pass"
    fired = _fired(resp.get("assessments", []))
    if any(":BLOCKED" in f or f.startswith(("topic:", "content:", "word")) for f in fired):
        return "block"
    text = " ".join(o.get("text", "") for o in resp.get("outputs", []))
    return "mask" if text and text != original else "block"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--guardrail-id", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--report", default="guardrail-report.out.json")
    args = ap.parse_args()

    client = boto3.client("bedrock-runtime", region_name=args.region)
    cases = json.loads(CASES.read_text())
    rows, failures = [], 0
    for c in cases:
        resp = client.apply_guardrail(
            guardrailIdentifier=args.guardrail_id,
            guardrailVersion=args.version,
            source=c["source"],
            content=[{"text": {"text": c["text"]}}],
        )
        got = classify(resp, c["text"])
        ok = c["expect"] == "either" or got == c["expect"]
        failures += not ok
        rows.append({"id": c["id"], "source": c["source"], "expect": c["expect"], "got": got, "ok": ok,
                     "fired": _fired(resp.get("assessments", []))})
        tag = "INFO" if c["expect"] == "either" else ("OK  " if ok else "FAIL")
        print(f"{tag} {c['id']:<30} expect={c['expect']:<5} got={got:<5} {', '.join(rows[-1]['fired'])}")
    Path(args.report).write_text(json.dumps(rows, indent=2))
    passed = len(cases) - failures
    print(f"\n{passed}/{len(cases)} cases matched")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
