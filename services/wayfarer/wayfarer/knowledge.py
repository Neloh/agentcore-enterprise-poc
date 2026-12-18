"""Read-only knowledge graph held in memory (ADR 0009).

Nodes and edges are JSON files under a knowledge directory (EFS in AWS, a local folder
in tests). Retrieval finds seed nodes by keyword overlap, then walks a bounded number
of hops so related facts come back together (a resort, its features, the policy that
applies). Every passage carries the file it came from, so answers can cite it.
Plain dicts are enough at this size, so there is no graph library dependency.
"""

from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {"a", "an", "the", "and", "or", "for", "to", "in", "of", "with", "is", "are", "on", "at", "my", "me", "i", "we",
         "which", "what", "that", "this", "it", "do", "does", "can", "you", "near", "from", "about", "know",
         "let", "tell", "show", "please", "want", "like", "would", "any", "some", "there", "has", "have", "be"}
_STEM = {"kids": "kid", "children": "child", "toddler": "child", "toddlers": "child", "families": "family",
         "vegetarian": "vegetarian", "resorts": "resort", "beaches": "beach", "flights": "flight"}


def _tokens(text: str) -> set[str]:
    return {_STEM.get(t, t) for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1}


@dataclass(frozen=True)
class Passage:
    node_id: str
    title: str
    text: str
    source: str
    via: str  # "match" or the relation path that led here


class KnowledgeGraph:
    def __init__(self, nodes: list[dict], edges: list[dict]):
        self.nodes = {n["id"]: n for n in nodes}
        self._adj: dict[str, list[tuple[str, str]]] = {i: [] for i in self.nodes}
        for e in edges:
            if e["from"] in self.nodes and e["to"] in self.nodes:
                self._adj[e["from"]].append((e["to"], e["rel"]))
                self._adj[e["to"]].append((e["from"], f"~{e['rel']}"))
        self._tok = {
            i: _tokens(n["title"] + " " + n["text"] + " " + n.get("type", "") + " " + n.get("offer_id", "").replace("-", ""))
            for i, n in self.nodes.items()
        }

    @classmethod
    def load(cls, root: Path) -> "KnowledgeGraph":
        root = Path(root).resolve()
        gdir = (root / "graph").resolve()
        if not gdir.is_relative_to(root):
            raise ValueError("graph directory escapes the knowledge root")
        nodes = json.loads((gdir / "nodes.json").read_text(encoding="utf-8"))
        edges = json.loads((gdir / "edges.json").read_text(encoding="utf-8"))
        return cls(nodes, edges)

    def search(self, query: str, seeds: int = 2, hops: int = 1, max_passages: int = 8) -> list[Passage]:
        q = _tokens(re.sub(r"\b([FR])-(\d+)\b", r"\1\2", query))
        scored = sorted(((len(q & t), i) for i, t in self._tok.items()), reverse=True)
        best = scored[0][0] if scored else 0
        # Only the strongest matches seed the walk, so one shared common word does not pull in unrelated nodes.
        seed_ids = [i for score, i in scored if score > 0 and score == best][:seeds]
        seen: dict[str, str] = {i: "match" for i in seed_ids}
        queue = deque((i, 0, "match") for i in seed_ids)
        while queue:
            node, depth, path = queue.popleft()
            if depth >= hops:
                continue
            for nxt, rel in self._adj[node]:
                if nxt not in seen:
                    seen[nxt] = f"{path} -{rel}->".replace("match ", "")
                    queue.append((nxt, depth + 1, seen[nxt]))
        out = []
        for nid, via in list(seen.items())[:max_passages]:
            n = self.nodes[nid]
            out.append(Passage(nid, n["title"], n["text"], n["source"], via))
        return out
