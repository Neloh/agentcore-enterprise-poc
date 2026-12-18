"""Reconcile AgentCore runtime endpoints with releases.json (ADR 0005). Run by an ArgoCD PostSync job.

DRY_RUN=true (default): validate and print the plan. No AWS calls, no credentials needed.
DRY_RUN=false: point each endpoint at its desired version with UpdateAgentRuntimeEndpoint.
  Idempotent: an endpoint already on the desired version is left alone. Needs short-lived AWS
  credentials for a role that may only update this runtime's endpoints (ADR 0013).

Rules checked before anything happens:
  - versions are positive integers, endpoint names are known
  - live may not be ahead of staging: a version reaches live only after staging
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ENDPOINTS = ("staging", "live")


class ReleaseError(ValueError):
    pass


def load(path: Path) -> dict:
    data = json.loads(Path(path).read_text())
    name = data.get("runtime_name")
    eps = data.get("endpoints") or {}
    if not isinstance(name, str) or not name:
        raise ReleaseError("runtime_name is required")
    unknown = set(eps) - set(ENDPOINTS)
    if unknown:
        raise ReleaseError(f"unknown endpoints: {sorted(unknown)}")
    for ep, v in eps.items():
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            raise ReleaseError(f"{ep}: version must be a positive integer")
    if "live" in eps and "staging" in eps and eps["live"] > eps["staging"]:
        raise ReleaseError("live is ahead of staging; promote to staging first")
    return {"runtime_name": name, "endpoints": eps}


def plan(desired: dict, current: dict[str, int | None]) -> list[dict]:
    steps = []
    for ep in ENDPOINTS:
        if ep not in desired["endpoints"]:
            continue
        want, have = desired["endpoints"][ep], current.get(ep)
        steps.append({"endpoint": ep, "from": have, "to": want, "action": "none" if have == want else "update"})
    return steps


class AgentCoreEndpoints:
    def __init__(self, client, runtime_name: str):
        self._c = client
        self._id = self._find(runtime_name)

    def _find(self, name: str) -> str:
        token = None
        while True:
            resp = self._c.list_agent_runtimes(**({"nextToken": token} if token else {}))
            for r in resp.get("agentRuntimes", []):
                if r.get("agentRuntimeName") == name:
                    return r["agentRuntimeId"]
            token = resp.get("nextToken")
            if not token:
                raise ReleaseError(f"runtime {name} not found")

    def current(self) -> dict[str, int | None]:
        out: dict[str, int | None] = {}
        for ep in ENDPOINTS:
            try:
                r = self._c.get_agent_runtime_endpoint(agentRuntimeId=self._id, endpointName=ep)
                # targetVersion is where an in-progress update is heading; prefer it so a re-run
                # during an update does not issue a second, duplicate update.
                v = r.get("targetVersion") or r.get("liveVersion")
                out[ep] = int(v) if v else None
            except self._c.exceptions.ResourceNotFoundException:
                out[ep] = None
        return out

    def apply(self, endpoint: str, version: int) -> None:
        self._c.update_agent_runtime_endpoint(agentRuntimeId=self._id, endpointName=endpoint, agentRuntimeVersion=str(version))


def main(argv: list[str] | None = None, client=None) -> int:
    path = Path(os.environ.get("RELEASES_FILE", "/release/releases.json"))
    dry = os.environ.get("DRY_RUN", "true") != "false"
    try:
        desired = load(path)
    except (ReleaseError, ValueError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 2
    if dry:
        print(json.dumps({"ok": True, "mode": "dry-run", "runtime": desired["runtime_name"],
                          "plan": plan(desired, {ep: None for ep in ENDPOINTS}),
                          "note": "No AWS calls made. Current versions unknown in dry-run."}))
        return 0
    if client is None:  # pragma: no cover - real AWS path
        import boto3

        client = boto3.client("bedrock-agentcore-control")
    eps = AgentCoreEndpoints(client, desired["runtime_name"])
    steps = plan(desired, eps.current())
    for s in steps:
        if s["action"] == "update":
            eps.apply(s["endpoint"], s["to"])
    print(json.dumps({"ok": True, "mode": "apply", "runtime": desired["runtime_name"], "plan": steps}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
