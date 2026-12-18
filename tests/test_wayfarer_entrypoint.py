import json

import pytest

from adapter import handler as adapter_handler
from wayfarer.agents import Deps
from wayfarer.entrypoint import USER_HEADER, Entrypoint, derive_runtime_session_id
from wayfarer.memory import InMemoryMemoryStore
from wayfarer.models import make_model_factory
from wayfarer.suppliers import MockSupplier
from wayfarer.workspace import Workspace


@pytest.fixture
def ep(tmp_path):
    return Entrypoint(Deps(memory=InMemoryMemoryStore(), workspace=Workspace(tmp_path), supplier=MockSupplier()))


def call(ep, actor="alice", header="alice", session="s1", rsid=None, **payload):
    p = {"actor_id": actor, "session_id": session, "message": "hello", **payload}
    headers = {USER_HEADER: header} if header is not None else {}
    return ep.handle(p, headers, rsid or derive_runtime_session_id(actor, session))


def test_chat_works_and_session_is_reused(ep):
    assert "Hello" in call(ep)["reply"]
    call(ep, message="call me Thandi")
    assert ep.deps.memory.get_profile("alice") == {"preferred_name": "Thandi"}
    assert len(ep._sessions) == 1


def test_actor_must_match_the_runtime_user_header_when_present(ep):
    assert call(ep, header="mallory")["status"] == 403
    assert call(ep, header="Alice")["status"] == 403


def test_missing_user_header_is_allowed_because_agentcore_does_not_forward_it(ep):
    # Lab finding: the container receives only the session ID and a workload access token.
    assert "reply" in call(ep, header=None)


def test_without_header_the_session_binding_still_rejects_another_users_session(ep):
    assert call(ep, header=None, rsid=derive_runtime_session_id("bob", "s1"))["status"] == 403


def test_header_name_is_case_insensitive(ep):
    r = ep.handle({"actor_id": "alice", "session_id": "s1", "message": "hi"},
                  {"X-Amzn-Bedrock-AgentCore-Runtime-User-Id": "alice"}, derive_runtime_session_id("alice", "s1"))
    assert "reply" in r


def test_runtime_session_must_belong_to_actor(ep):
    assert call(ep, rsid=derive_runtime_session_id("bob", "s1"))["status"] == 403
    assert call(ep, rsid="wf-" + "0" * 40)["status"] == 403


@pytest.mark.parametrize("actor", ["bob/facts", "", None, 5, "a b"])
def test_invalid_actor_rejected(ep, actor):
    assert ep.handle({"actor_id": actor, "message": "x"}, {USER_HEADER: str(actor)}, "wf-x")["status"] == 400


def test_bad_message_and_op(ep):
    assert call(ep, message="")["status"] == 400
    assert call(ep, message="x" * 4001)["status"] == 400
    assert call(ep, op="drop_tables")["status"] == 400
    assert ep.handle([], {}, "x")["status"] == 400


def test_session_cache_is_bounded(tmp_path):
    ep = Entrypoint(Deps(memory=InMemoryMemoryStore(), workspace=Workspace(tmp_path), supplier=MockSupplier()), max_sessions=2)
    for s in ("s1", "s2", "s3"):
        call(ep, session=s)
    assert len(ep._sessions) == 2


def test_memory_list_and_forget(ep):
    call(ep, message="call me Thandi")
    assert call(ep, op="memory_list")["records"] == [{"id": "preferred_name", "text": "Thandi"}]
    assert call(ep, op="memory_forget")["complete"] is True
    assert call(ep, op="memory_list")["records"] == []


def test_adapter_and_runtime_derive_the_same_session_id():
    assert adapter_handler._runtime_session_id("alice", "s1") == derive_runtime_session_id("alice", "s1")


def test_stub_is_default_and_bedrock_builds_without_calling_aws():
    assert make_model_factory({}) is not None
    f = make_model_factory({"MODEL_PROVIDER": "bedrock", "GUARDRAIL_ID": "g", "GUARDRAIL_VERSION": "1"})
    cfg = f("supervisor").get_config()
    assert cfg["guardrail_id"] == "g" and cfg["guardrail_version"] == "1"
    assert cfg["guardrail_latest_message"] is False and cfg["guardrail_redact_output"] is True
    assert cfg["guardrail_trace"] == "disabled"  # trace would carry original PII values


def test_bedrock_without_guardrail_fails_closed():
    from wayfarer.models import GuardrailNotConfigured

    with pytest.raises(GuardrailNotConfigured):
        make_model_factory({"MODEL_PROVIDER": "bedrock"})
    with pytest.raises(GuardrailNotConfigured):
        make_model_factory({"MODEL_PROVIDER": "bedrock", "GUARDRAIL_ID": "g", "GUARDRAIL_VERSION": "DRAFT"})
    assert make_model_factory({"MODEL_PROVIDER": "bedrock", "WAYFARER_ALLOW_NO_GUARDRAIL": "true"}) is not None


def test_blocked_messages_match_the_guardrail_template():
    from pathlib import Path

    from wayfarer.models import BLOCKED_INPUT, BLOCKED_OUTPUT

    tpl = (Path(__file__).resolve().parents[1] / "infra" / "guardrail.yaml").read_text()
    flat = " ".join(tpl.split())
    assert BLOCKED_INPUT in flat and BLOCKED_OUTPUT in flat


def test_error_payload_from_runtime_is_never_shown_as_a_reply():
    from adapter.config import Settings
    from adapter.runtime import AgentCoreRuntimeClient, RuntimeRejected

    class Body:
        def read(self, n):
            return json.dumps({"error": {"code": "actor_mismatch", "message": "x"}, "status": 403}).encode()

    class Client:
        def invoke_agent_runtime(self, **kw):
            return {"response": Body()}

    with pytest.raises(RuntimeRejected):
        AgentCoreRuntimeClient(Settings(), client=Client()).invoke(actor="a", runtime_session_id="r", payload={}, trace_parent="t")
