import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REL = ROOT / "deploy" / "gitops" / "apps" / "release"
spec = importlib.util.spec_from_file_location("promote", REL / "promote.py")
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)


def write(tmp_path, data):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(data))
    return p


def test_committed_release_file_is_valid():
    assert pr.load(REL / "releases.json")["runtime_name"] == "wayfarer_agent"


@pytest.mark.parametrize("eps,msg", [
    ({"staging": 1, "live": 2}, "ahead of staging"),
    ({"staging": 0}, "positive"),
    ({"staging": "3"}, "positive"),
    ({"staging": True}, "positive"),
    ({"prod": 1}, "unknown"),
])
def test_invalid_releases_rejected(tmp_path, eps, msg):
    with pytest.raises(pr.ReleaseError, match=msg):
        pr.load(write(tmp_path, {"runtime_name": "x", "endpoints": eps}))


def test_dry_run_makes_no_calls(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RELEASES_FILE", str(write(tmp_path, {"runtime_name": "x", "endpoints": {"staging": 2, "live": 1}})))
    monkeypatch.delenv("DRY_RUN", raising=False)

    class Boom:
        def __getattr__(self, n):
            raise AssertionError("no AWS calls in dry-run")

    assert pr.main(client=Boom()) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "dry-run"


class FakeControl:
    class exceptions:
        class ResourceNotFoundException(Exception):
            pass

    def __init__(self, current):
        self.current = dict(current)
        self.updates = []

    def list_agent_runtimes(self, **kw):
        if "nextToken" not in kw:
            return {"agentRuntimes": [{"agentRuntimeName": "other", "agentRuntimeId": "o-1"}], "nextToken": "p2"}
        return {"agentRuntimes": [{"agentRuntimeName": "wayfarer_agent", "agentRuntimeId": "w-1"}]}

    def get_agent_runtime_endpoint(self, agentRuntimeId, endpointName):
        if endpointName not in self.current:
            raise self.exceptions.ResourceNotFoundException()
        return {"liveVersion": str(self.current[endpointName])}

    def update_agent_runtime_endpoint(self, agentRuntimeId, endpointName, agentRuntimeVersion):
        assert agentRuntimeId == "w-1"
        self.updates.append((endpointName, agentRuntimeVersion))
        self.current[endpointName] = int(agentRuntimeVersion)


def test_apply_updates_only_what_differs_and_is_idempotent(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RELEASES_FILE", str(write(tmp_path, {"runtime_name": "wayfarer_agent", "endpoints": {"staging": 3, "live": 2}})))
    monkeypatch.setenv("DRY_RUN", "false")
    fake = FakeControl({"staging": 3, "live": 1})
    assert pr.main(client=fake) == 0
    assert fake.updates == [("live", "2")]
    pr.main(client=fake)  # second run: nothing to do
    assert fake.updates == [("live", "2")]


def test_bad_file_exits_nonzero_without_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("RELEASES_FILE", str(write(tmp_path, {"runtime_name": "x", "endpoints": {"staging": 1, "live": 5}})))
    monkeypatch.setenv("DRY_RUN", "false")
    assert pr.main(client=FakeControl({})) == 2
