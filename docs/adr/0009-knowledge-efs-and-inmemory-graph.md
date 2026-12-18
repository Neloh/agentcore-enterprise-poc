# 0009. Knowledge: EFS files and an in-memory graph

Status: accepted

## Context
The agent must answer from business knowledge (policies, destinations, suppliers) and
follow relationships between them. A managed graph database is a standing cost.

## Decision
- Business knowledge is Markdown and JSON files on an EFS access point mounted read-only at `/mnt/knowledge` through the runtime's file system configuration.
- The swarm's shared workspace is a second EFS access point mounted read-write at `/mnt/workspace`, with a folder per session.
- At startup the agent loads `/mnt/knowledge/graph/*.json` (nodes and edges) into an in-memory graph (networkx). Retrieval does a keyword/embedding match to find seed nodes, then walks the graph a bounded number of hops and returns the connected passages with their source file.
- Every answer from knowledge cites the file it came from.

## Consequences
- No graph database to run. The graph is rebuilt on each cold start, so it must stay small (thousands of nodes).
- Knowledge updates are file changes on EFS, with no redeploy. Access to the knowledge mount is read-only for agents.
- EFS needs a VPC. The runtime runs in VPC mode, which also affects ADR 0004 (reachability). To verify: runtime VPC mode, and the mount behaviour, in us-east-1.

## Phase 3 implementation notes
- `services/wayfarer/wayfarer/knowledge.py` loads `knowledge/graph/nodes.json` and `edges.json` into plain dictionaries. No graph library is needed at this size, so the earlier mention of networkx is dropped.
- Retrieval: keyword overlap picks seed nodes, then a bounded walk (default one hop) returns related nodes, each with its source file. Tests show a question about toddlers reaches a resort through the "Child friendly" feature and then the children travel policy.
- The itinerary agent has a `query_knowledge` tool. The tool says so when the knowledge base is unavailable or has no match, and the prompt tells it not to guess.
- Keyword matching is a deliberate first step. Embedding-based seed selection is a later improvement and is not built.
- Not done: loading from the EFS mount. The loader takes a directory, and the EFS mount in AWS is a deployment step still to verify.
