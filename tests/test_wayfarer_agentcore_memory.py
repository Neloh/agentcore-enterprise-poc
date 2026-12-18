import boto3
import pytest
from botocore.exceptions import ClientError, ParamValidationError
from botocore.validate import validate_parameters

from wayfarer.agentcore_memory import AgentCoreMemoryStore
from wayfarer.memory import InvalidActor, KeyNotAllowed, MemoryUnavailable

_REAL = boto3.client("bedrock-agentcore", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
PAGE = 2  # small pages so pagination loops are exercised


def _check(op_name: str, params: dict) -> None:
    """Fail if a call uses parameters the real service model does not define."""
    shape = _REAL.meta.service_model.operation_model(op_name).input_shape
    try:
        validate_parameters(params, shape)
    except ParamValidationError as e:  # pragma: no cover
        pytest.fail(f"{op_name}: {e}")


class FakeAgentCore:
    """Mimics the behaviour seen in the lab: exact-namespace listing, async extraction, events and records are independent."""

    def __init__(self):
        self.events: dict[tuple[str, str], dict[str, dict]] = {}
        self.records: dict[str, dict[str, str]] = {}  # namespace -> {id: text}
        self.tokens: set[str] = set()
        self.fail_ops: set[str] = set()
        self._n = 0

    def _id(self, p):
        import uuid

        return f"{p}-{uuid.uuid4()}"  # same shape as real IDs (mem-<uuid>, 40 characters)

    def _guard(self, op, params):
        _check(op, params)
        if op in self.fail_ops:
            raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "x"}}, op)

    def _page(self, items, kw):
        start = int(kw.get("nextToken", 0))
        chunk = items[start : start + PAGE]
        out = {"nextToken": str(start + PAGE)} if start + PAGE < len(items) else {}
        return chunk, out

    def create_event(self, **kw):
        self._guard("CreateEvent", kw)
        if kw["clientToken"] in self.tokens:
            return {"event": {"eventId": "dup"}}
        self.tokens.add(kw["clientToken"])
        eid = self._id("evt")
        self.events.setdefault((kw["actorId"], kw["sessionId"]), {})[eid] = kw
        return {"event": {"eventId": eid}}

    def extract(self, actor, kind, text):  # stands in for the asynchronous strategy extraction
        self.records.setdefault(f"/users/{actor}/{kind}", {})[self._id("mem")] = text

    def list_sessions(self, **kw):
        self._guard("ListSessions", kw)
        sessions = sorted({s for (a, s) in self.events if a == kw["actorId"]})
        chunk, extra = self._page(sessions, kw)
        return {"sessionSummaries": [{"sessionId": s} for s in chunk], **extra}

    def list_events(self, **kw):
        self._guard("ListEvents", kw)
        ids = list(self.events.get((kw["actorId"], kw["sessionId"]), {}))
        chunk, extra = self._page(ids, kw)
        return {"events": [{"eventId": i} for i in chunk], **extra}

    def delete_event(self, **kw):
        self._guard("DeleteEvent", kw)
        self.events[(kw["actorId"], kw["sessionId"])].pop(kw["eventId"])
        return {"eventId": kw["eventId"]}

    def list_memory_records(self, **kw):
        self._guard("ListMemoryRecords", kw)
        items = list(self.records.get(kw["namespace"], {}).items())  # exact match only
        chunk, extra = self._page(items, kw)
        return {"memoryRecordSummaries": [{"memoryRecordId": i, "content": {"text": t}} for i, t in chunk], **extra}

    def batch_delete_memory_records(self, **kw):
        self._guard("BatchDeleteMemoryRecords", kw)
        ok, bad = [], []
        for r in kw["records"]:
            hit = [ns for ns, d in self.records.items() if r["memoryRecordId"] in d]
            if hit:
                del self.records[hit[0]][r["memoryRecordId"]]
                ok.append(r)
            else:
                bad.append(r)
        return {"successfulRecords": ok, "failedRecords": bad}


@pytest.fixture
def fake():
    return FakeAgentCore()


@pytest.fixture
def store(fake):
    return AgentCoreMemoryStore(fake, "wayfarer_mem-AbCdEf1234", clock=lambda: 1_800_000_000)


def test_namespace_is_built_only_from_a_valid_actor(store):
    assert store.namespace("alice", "facts") == "/users/alice/facts"
    for bad in ("bob/facts", "../x", "a b", "", "x" * 129, None):
        with pytest.raises(InvalidActor):
            store.namespace(bad, "facts")
    with pytest.raises(ValueError):
        store.namespace("alice", "../other")


def test_remember_writes_an_event_and_is_idempotent(store, fake):
    store.remember("alice", "seat_preference", "aisle")
    store.remember("alice", "seat_preference", "aisle")  # retry with same client token
    assert sum(len(v) for v in fake.events.values()) == 1
    (evt,) = next(iter(fake.events.values())).values()
    assert "seat preference is aisle" in evt["payload"][0]["conversational"]["content"]["text"]


def test_remember_applies_the_same_rules_as_the_in_memory_store(store):
    with pytest.raises(KeyNotAllowed):
        store.remember("alice", "religion", "x")
    with pytest.raises(KeyNotAllowed):
        store.remember("alice", "dietary", "4111 1111 1111 1111")


def test_profile_reads_every_strategy_namespace_and_pages(store, fake):
    for i in range(3):
        fake.extract("alice", "facts", f"fact {i}")
    fake.extract("alice", "preferences", "likes aisle")
    fake.extract("bob", "facts", "bob private")
    profile = store.get_profile("alice")
    assert sorted(profile.values()) == ["fact 0", "fact 1", "fact 2", "likes aisle"]
    assert "bob private" not in profile.values()


def test_forget_deletes_events_and_records_and_leaves_other_users(store, fake):
    store.remember("alice", "dietary", "vegetarian")
    store.remember("alice", "home_location", "Durban")
    store.remember("bob", "dietary", "vegan")
    for i in range(5):
        fake.extract("alice", "facts", f"a{i}")
    fake.extract("alice", "preferences", "p")
    fake.extract("bob", "facts", "b0")
    report = store.delete_all("alice")
    assert report.complete and report.events_deleted == 2 and report.records_deleted == 6
    assert store.get_profile("alice") == {} and store.verify_forgotten("alice")
    assert store.get_profile("bob") == {"fact_1": "b0"}
    assert any(a == "bob" for (a, _s) in fake.events)  # bob's events survive


def test_records_extracted_after_delete_are_caught_by_verify(store, fake):
    store.remember("alice", "dietary", "vegetarian")
    assert store.delete_all("alice").complete
    fake.extract("alice", "facts", "late extraction")  # in-flight extraction lands after the delete
    assert store.verify_forgotten("alice") is False


def test_delete_record_refuses_other_users_records(store, fake):
    fake.extract("bob", "facts", "bob private")
    bob_id = next(iter(fake.records["/users/bob/facts"]))
    assert store.delete_record("alice", bob_id) is False
    assert store.get_profile("bob")


def test_service_errors_become_memory_unavailable(store, fake):
    fake.fail_ops.add("ListMemoryRecords")
    with pytest.raises(MemoryUnavailable):
        store.get_profile("alice")
