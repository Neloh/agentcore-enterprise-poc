"""The harness must not let a reply claim a save that did not happen (real-model finding 1)."""

import pytest

from wayfarer.agents import Deps, default_model_factory
from wayfarer.charter import SYSTEM_PROMPT
from wayfarer.memory import InMemoryMemoryStore
from wayfarer.session import SAVE_CLAIM_RE, SAVE_CORRECTION, WayfarerSession
from wayfarer.stub import RuleStub
from wayfarer.suppliers import MockSupplier
from wayfarer.workspace import Workspace


@pytest.fixture
def deps(tmp_path):
    return Deps(memory=InMemoryMemoryStore(), workspace=Workspace(tmp_path), supplier=MockSupplier())


def lying_supervisor(role):
    """Behaves like the real model did: answers directly and claims to remember, without delegating."""
    if role == "supervisor":
        return RuleStub([], "Hi Thandi! I've noted that you're from Durban and prefer aisle seats. I'll remember these preferences.")
    return default_model_factory(role)


def test_false_save_claim_is_corrected_and_counted(deps):
    s = WayfarerSession("alice", "s1", deps, model_factory=lying_supervisor)
    reply = s.chat("Hi, please call me Thandi. I'm from Durban and I prefer aisle seats.")
    assert reply.endswith(SAVE_CORRECTION) and s.corrections == 1
    assert deps.memory.get_profile("alice") == {}
    assert s.last_turn == {"tools": [], "saved": []}


def test_true_save_claim_is_left_alone(deps):
    s = WayfarerSession("alice", "s1", deps)
    reply = s.chat("Please call me Thandi")
    assert SAVE_CORRECTION not in reply
    assert s.last_turn["saved"] == ["preferred_name"]
    assert [t["tool"] for t in s.last_turn["tools"]] == ["profile_agent", "remember_preference"]


def test_turn_record_resets_each_turn(deps):
    s = WayfarerSession("alice", "s1", deps)
    s.chat("Please call me Thandi")
    s.chat("find flights from Durban to Mauritius")
    assert s.last_turn["saved"] == [] and "search_flights" in [t["tool"] for t in s.last_turn["tools"]]


@pytest.mark.parametrize("text", [
    "I've noted that you prefer aisle seats.",
    "I'll remember these preferences for next time.",
    "Got it, I have saved your seat preference.",
    "Noted your dietary preference.",
    "I'll keep that in mind.",
])
def test_claim_patterns_match(text):
    assert SAVE_CLAIM_RE.search(text)


@pytest.mark.parametrize("text", [
    "Here are three flights from Durban to Mauritius.",
    "Remember to bring your passport to the airport.",  # advice, not a claim about our storage
    "I can save you money with the Zanzibar option.",
])
def test_ordinary_replies_do_not_match(text):
    assert not SAVE_CLAIM_RE.search(text)


def test_prompt_states_the_rules_found_in_the_lab():
    p = SYSTEM_PROMPT.lower()
    for rule in ("call profile_agent to save it in", "only say that you saved", "call search_agent straight away",
                 "call payments_agent", "never ask for passport"):
        assert rule in p, rule


def test_entrypoint_returns_meta_but_adapter_shows_only_reply(deps):
    from wayfarer.entrypoint import USER_HEADER, Entrypoint, derive_runtime_session_id

    ep = Entrypoint(deps)
    r = ep.handle({"actor_id": "alice", "session_id": "s1", "message": "Please call me Thandi"},
                  {USER_HEADER: "alice"}, derive_runtime_session_id("alice", "s1"))
    assert r["meta"]["saved"] == ["preferred_name"]
