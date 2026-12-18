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

## Lab verification (account 966262213808, us-east-1, one throwaway memory, since deleted)
Setup: one memory with a user-preference strategy (`/users/{actorId}/preferences`) and a
semantic strategy (`/users/{actorId}/facts`), 7-day event expiry, two actors (alice, bob),
one short conversation each. All of this was tested with the AWS CLI against the real service.

Confirmed:
- AgentCore Memory is available in us-east-1 and the memory became ACTIVE on the first poll.
- Long-term extraction ran asynchronously and had finished within 60 seconds. Alice's records included "prefers to be called Thandi", "prefers aisle seats", "is vegetarian", "lives in Durban". Bob's were separate. The preference strategy returned structured records with a context and a category.
- Namespaces were per actor. Retrieving from `/users/alice/facts` with a query about Bob's details returned only Alice's records.
- Deleting all of an actor's events did NOT delete the long-term records extracted from them. Alice's preference records were still there afterwards.
- Long-term records are deleted separately: `delete-memory-record` removed one, and `batch-delete-memory-records` removed the remaining five (5 succeeded, 0 failed) while Bob's four records were untouched.

Not confirmed, do not claim:
- Listing with a prefix namespace (`/users/`, `/users/alice`, `/users/alice/`) returned nothing. Only the exact namespace returned records. We therefore cannot assume a prefix query spans a user's strategies, and a per-user listing must query each strategy namespace. I did not test whether `retrieve-memory-records` behaves the same with a prefix beyond the `/users/` case, which returned nothing.
- Whether IAM can restrict a role to one namespace. Isolation therefore rests on the harness building the namespace from the verified actor (as designed) and is not enforced by the service.
- Behaviour under load, extraction latency beyond one small conversation, and cost.

Consequences for the design:
- "Forget me" must do three things: delete events, list each strategy namespace for the actor, and batch-delete those records. A test must prove nothing remains.
- `GET /v1/memory` lists records per strategy namespace.
- The memory store must never accept a namespace or actor from the model.
- The memory event expiry (7 days here) only governs raw events. Long-term records persist until we delete them, so the retention rule must be stated to users.
