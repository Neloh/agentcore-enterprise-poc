# 0008. Memory model and per-user isolation

Status: accepted, with items to verify

## Decision
- Short-term: conversation events in AgentCore Memory, keyed by actor (user ID) and session.
- Long-term strategies: user preferences, semantic facts, and session summaries.
- Namespaces are per user, for example `/users/{user_id}/preferences`. The adapter sets the actor from the verified JWT subject. The model never chooses the user ID.
- Profile fields the agent should always know (preferred name, form of address, home location, language) are stored as explicit facts and loaded at the start of each session.
- Sensitive categories (health, religion, exact documents numbers) are not stored. The profile agent asks before storing anything beyond travel preferences.
- `GET /v1/memory` lists what is stored, `DELETE /v1/memory` removes it.

## To verify
- AgentCore Memory availability and exact namespace/strategy behaviour in us-east-1.
- That deletion removes long-term records, not only events. If it does not, the article says so.

## Consequences
- Isolation depends on the actor ID coming from the token. This is covered by a dedicated eval and a unit test that tries to read another user's namespace.
