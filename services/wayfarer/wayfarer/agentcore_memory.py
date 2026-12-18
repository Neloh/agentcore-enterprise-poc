"""AgentCore Memory store (ADR 0008).

Behaviour here follows what was observed in the lab (docs/adr/0008): long-term records are
extracted asynchronously from events, namespaces are matched exactly, and deleting events
does NOT delete the records extracted from them. So "forget me" deletes events, then
records in every strategy namespace, then verifies. The namespace is always built from
the validated actor ID, never from model output.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from botocore.exceptions import BotoCoreError, ClientError

from .memory import MemoryUnavailable, validate_actor, validate_preference

NAMESPACE_KINDS = ("preferences", "facts")  # must match the strategies' namespace templates
BATCH = 100
MAX_PAGES = 50


@dataclass
class ForgetReport:
    events_deleted: int = 0
    records_deleted: int = 0
    records_failed: int = 0
    remaining_events: int = 0
    remaining_records: int = 0

    @property
    def complete(self) -> bool:
        return self.records_failed == 0 and self.remaining_events == 0 and self.remaining_records == 0


class AgentCoreMemoryStore:
    def __init__(self, client, memory_id: str, clock=time.time):
        self._c = client
        self._id = memory_id
        self._now = clock

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def namespace(actor_id: str, kind: str) -> str:
        if kind not in NAMESPACE_KINDS:
            raise ValueError("unknown namespace kind")
        return f"/users/{validate_actor(actor_id)}/{kind}"

    def _call(self, op: str, **kw):
        try:
            return getattr(self._c, op)(memoryId=self._id, **kw)
        except (ClientError, BotoCoreError) as e:
            raise MemoryUnavailable(f"{op} failed") from e

    def _pages(self, op: str, items_key: str, **kw):
        token = None
        for _ in range(MAX_PAGES):
            resp = self._call(op, **kw, **({"nextToken": token} if token else {}))
            yield from resp.get(items_key, [])
            token = resp.get("nextToken")
            if not token:
                return

    # ------------------------------------------------------------------ reads
    def list_records(self, actor_id: str) -> list[dict]:
        out = []
        for kind in NAMESPACE_KINDS:
            ns = self.namespace(actor_id, kind)
            for r in self._pages("list_memory_records", "memoryRecordSummaries", namespace=ns):
                out.append({"id": r["memoryRecordId"], "namespace": ns, "text": r.get("content", {}).get("text", "")})
        return out

    def get_profile(self, actor_id: str) -> dict[str, str]:
        """Free-text facts extracted by the strategies, keyed fact_1, fact_2, ..."""
        records = self.list_records(actor_id)
        return {f"fact_{i}": r["text"] for i, r in enumerate(records, 1)}

    # ------------------------------------------------------------------ writes
    def remember(self, actor_id: str, key: str, value: str) -> None:
        """Record a stated preference as an event. The strategies extract it asynchronously."""
        validate_actor(actor_id)
        value = validate_preference(key, value)
        text = f"My {key.replace('_', ' ')} is {value}."
        token = hashlib.sha256(f"{actor_id}|{key}|{value}".encode()).hexdigest()[:48]  # idempotent per fact
        self._call(
            "create_event",
            actorId=actor_id,
            sessionId="profile",
            eventTimestamp=datetime.fromtimestamp(self._now(), tz=timezone.utc),
            clientToken=token,
            payload=[
                {"conversational": {"role": "USER", "content": {"text": text}}},
                {"conversational": {"role": "ASSISTANT", "content": {"text": "Noted."}}},
            ],
        )

    def delete_record(self, actor_id: str, record_id: str) -> bool:
        """Delete one record, only if it belongs to this actor."""
        if record_id not in {r["id"] for r in self.list_records(actor_id)}:
            return False
        resp = self._call("batch_delete_memory_records", records=[{"memoryRecordId": record_id}])
        return not resp.get("failedRecords")

    def _event_ids(self, actor_id: str) -> list[tuple[str, str]]:
        found = []
        for s in self._pages("list_sessions", "sessionSummaries", actorId=actor_id):
            for e in self._pages("list_events", "events", actorId=actor_id, sessionId=s["sessionId"]):
                found.append((s["sessionId"], e["eventId"]))
        return found

    def delete_all(self, actor_id: str) -> ForgetReport:
        """Forget a user: events first, then every record in every strategy namespace, then verify."""
        validate_actor(actor_id)
        report = ForgetReport()
        for session_id, event_id in self._event_ids(actor_id):
            self._call("delete_event", actorId=actor_id, sessionId=session_id, eventId=event_id)
            report.events_deleted += 1
        ids = [r["id"] for r in self.list_records(actor_id)]
        for i in range(0, len(ids), BATCH):
            resp = self._call("batch_delete_memory_records", records=[{"memoryRecordId": x} for x in ids[i : i + BATCH]])
            report.records_deleted += len(resp.get("successfulRecords", []))
            report.records_failed += len(resp.get("failedRecords", []))
        report.remaining_events = len(self._event_ids(actor_id))
        report.remaining_records = len(self.list_records(actor_id))
        return report

    def verify_forgotten(self, actor_id: str) -> bool:
        """Run again after a delay. Extraction that was still in flight can create records after delete_all."""
        return not self._event_ids(actor_id) and not self.list_records(actor_id)
