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

## Revision (user direction): EFS holds proprietary knowledge only
Decision change: the shared read-write workspace no longer lives on EFS.
- EFS (bring-your-own) is mounted read-only at `/mnt/knowledge` and holds only the proprietary business files: the graph JSON, destination, resort, supplier and policy documents. The point of including it is to show the bring-your-own option for data the business owns.
- The swarm's scratch workspace (`plan.md`, `tasks.json`, per-agent notes) uses AgentCore managed session storage at `/mnt/workspace`. It needs no VPC and is isolated per session. Documented limits: it is a preview feature, it expires after 14 days idle, and it resets when the runtime version is updated. That is acceptable for scratch notes and must not hold anything we need to keep.
- Amazon S3 Files or a plain S3 bucket are valid alternatives for the same data. A bucket mount needs no VPC. EFS was chosen because the account already has a VPC for it and the user asked for it. If the VPC requirement gets in the way (see the telemetry ADR), switching the knowledge mount to S3 is the fallback.

Network (from lab inspection, account 966262213808, us-east-1, VPC `vpc-0b6f0ffdcd2089e3f`, tag "VPC - emr-vpc-2"):
- DNS support and hostnames are enabled.
- Private subnets used: `subnet-00e87e71bfa52420c` (us-east-1a) and `subnet-0e00b11764a056169` (us-east-1b). Both route to NAT gateway `nat-0ecb6db1587d5785b`, which gives the runtime outbound HTTPS for Slack.
- The VPC is shared with many other lab resources. The template only adds a new security group, file system, mount targets and access point. It changes nothing that exists.

Implementation: `infra/knowledge-efs.yaml` (lints clean, not deployed). It encrypts the file system, denies non-TLS access, denies any mount that does not go through the access point, allows NFS only from the runtime's own security group, and retains the file system if the stack is deleted.

To verify at deploy time, none of this is proven yet:
- That EFS accepts the wildcard resource in the file system policy.
- That a runtime in VPC mode can mount the access point read-only using its execution role, and what permissions that role needs.
- That a runtime in this VPC reaches AgentCore Memory, Bedrock and ECR. The VPC has endpoints for ECR, STS and CloudWatch Logs but none for Bedrock or AgentCore, so those calls would go through the NAT gateway.
