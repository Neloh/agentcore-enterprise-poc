from pathlib import Path

import pytest

from wayfarer.agents import Deps
from wayfarer.knowledge import KnowledgeGraph
from wayfarer.memory import InMemoryMemoryStore
from wayfarer.session import WayfarerSession
from wayfarer.suppliers import MockSupplier
from wayfarer.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1] / "knowledge"


@pytest.fixture(scope="module")
def kg():
    return KnowledgeGraph.load(ROOT)


def titles(passages):
    return {p.title for p in passages}


def test_graph_walk_returns_related_facts_with_sources(kg):
    hits = kg.search("which resort suits a toddler")
    t = titles(hits)
    assert "Beachfront resort, Mauritius" in t  # reached through the Child friendly feature
    assert "Travelling with children" in t  # policy linked from the feature
    assert all(p.source.endswith(".md") for p in hits)


def test_hops_bound_the_walk(kg):
    one = kg.search("vegetarian", hops=1)
    zero = kg.search("vegetarian", hops=0)
    assert len(zero) <= len(one) and {p.via for p in zero} == {"match"}


def test_no_match_returns_nothing(kg):
    assert kg.search("quantum chromodynamics") == []


def test_dangling_edges_are_ignored():
    g = KnowledgeGraph([{"id": "a", "type": "x", "title": "alpha", "text": "alpha", "source": "a.md"}],
                       [{"from": "a", "to": "missing", "rel": "R"}])
    assert [p.node_id for p in g.search("alpha")] == ["a"]


def test_agent_answers_from_knowledge_and_cites_file(tmp_path, kg):
    deps = Deps(memory=InMemoryMemoryStore(), workspace=Workspace(tmp_path), supplier=MockSupplier(), knowledge=kg)
    reply = WayfarerSession("alice", "s1", deps).chat("which resort suits a toddler?")
    assert "resorts/r-201.md" in reply


def test_missing_knowledge_is_reported_not_invented(tmp_path):
    deps = Deps(memory=InMemoryMemoryStore(), workspace=Workspace(tmp_path), supplier=MockSupplier(), knowledge=None)
    assert "not available" in WayfarerSession("alice", "s1", deps).chat("which resort suits a toddler?")


def test_offer_id_finds_its_resort(kg):
    assert kg.search("R-201")[0].title == "Beachfront resort, Mauritius"


def test_unknown_place_is_not_invented(tmp_path, kg):
    from wayfarer.agents import Deps

    deps = Deps(memory=InMemoryMemoryStore(), workspace=Workspace(tmp_path), supplier=MockSupplier(), knowledge=kg)
    reply = WayfarerSession("alice", "s1", deps).chat("Let me know about Suncity resortrt")
    assert "no information about that" in reply


def test_filler_words_do_not_match(kg):
    assert kg.search("let me know about it please") == []
    assert "Mauritius airport" not in titles(kg.search("tell me about the Zanzibar resort"))
