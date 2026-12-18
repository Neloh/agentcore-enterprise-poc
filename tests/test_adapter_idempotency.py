import threading

import boto3
import pytest
from moto import mock_aws

from adapter.idempotency import IdempotencyStore, Outcome

TABLE = "idem"


class AtomicClient:
    """moto has no locking, so a conditional check and its write can interleave across threads.
    Real DynamoDB makes each single-item conditional write atomic. Serialising calls models that
    guarantee, so the concurrency tests check our algorithm, not moto's thread safety."""

    def __init__(self, client):
        self._c = client
        self._lock = threading.Lock()

    def __getattr__(self, name):
        fn = getattr(self._c, name)

        def call(*a, **kw):
            with self._lock:
                return fn(*a, **kw)

        return call


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def ddb(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        c = boto3.client("dynamodb", region_name="us-east-1")
        c.create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield AtomicClient(c)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(ddb, clock):
    return IdempotencyStore(ddb, TABLE, lease_seconds=30, ttl_seconds=3600, clock=clock)


def test_first_acquires_then_in_progress_then_replay(store):
    a = store.begin("u#k1", "h1")
    assert a.outcome is Outcome.ACQUIRED
    b = store.begin("u#k1", "h1")
    assert b.outcome is Outcome.IN_PROGRESS and b.retry_after >= 1
    assert store.complete("u#k1", a.owner, 200, '{"reply":"hi"}')
    c = store.begin("u#k1", "h1")
    assert (c.outcome, c.status_code, c.body) == (Outcome.REPLAY, 200, '{"reply":"hi"}')


def test_same_key_different_request_is_mismatch(store):
    a = store.begin("u#k1", "h1")
    assert store.begin("u#k1", "OTHER").outcome is Outcome.MISMATCH
    store.complete("u#k1", a.owner, 200, "x")
    assert store.begin("u#k1", "OTHER").outcome is Outcome.MISMATCH


def test_keys_are_scoped_by_actor(store):
    assert store.begin(store.make_pk("alice", "k1"), "h").outcome is Outcome.ACQUIRED
    assert store.begin(store.make_pk("bob", "k1"), "h").outcome is Outcome.ACQUIRED


def test_release_lets_the_client_retry(store):
    a = store.begin("u#k1", "h1")
    assert store.release("u#k1", a.owner)
    assert store.begin("u#k1", "h1").outcome is Outcome.ACQUIRED


def test_expired_lease_is_taken_over_and_old_owner_is_fenced(store, clock):
    a = store.begin("u#k1", "h1")
    clock.t += 31  # lease over, the first Lambda is presumed dead
    b = store.begin("u#k1", "h1")
    assert b.outcome is Outcome.ACQUIRED and b.owner != a.owner
    assert store.complete("u#k1", a.owner, 200, "stale") is False  # old owner cannot overwrite
    assert store.release("u#k1", a.owner) is False
    assert store.complete("u#k1", b.owner, 200, "fresh")
    assert store.begin("u#k1", "h1").body == "fresh"


def test_expired_record_is_reusable_even_with_different_request(store, clock):
    a = store.begin("u#k1", "h1")
    store.complete("u#k1", a.owner, 200, "old")
    clock.t += 3601  # past TTL, DynamoDB may not have deleted it yet
    b = store.begin("u#k1", "h2")
    assert b.outcome is Outcome.ACQUIRED


def test_concurrent_duplicates_run_once(store):
    results, barrier = [], threading.Barrier(12)

    def worker():
        barrier.wait()
        results.append(store.begin("u#race", "h").outcome)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(Outcome.ACQUIRED) == 1
    assert results.count(Outcome.IN_PROGRESS) == 11


def test_concurrent_takeover_has_one_winner(store, clock):
    store.begin("u#race", "h")
    clock.t += 31
    results, barrier = [], threading.Barrier(8)

    def worker():
        barrier.wait()
        results.append(store.begin("u#race", "h").outcome)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(Outcome.ACQUIRED) == 1
