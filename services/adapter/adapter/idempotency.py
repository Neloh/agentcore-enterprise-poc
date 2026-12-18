"""Request-level idempotency on DynamoDB (ADR 0003).

One item per (actor, Idempotency-Key). The key is scoped by the verified actor, so one
user can never replay or collide with another user's key.

States: IN_PROGRESS (holds a lease with an owner token) and DONE (stores the response).
All transitions are conditional writes, so concurrent duplicates cannot both run:
  begin      put if absent                      -> ACQUIRED
             existing DONE, same hash           -> REPLAY (stored response)
             existing, different hash           -> MISMATCH
             existing IN_PROGRESS, lease live   -> IN_PROGRESS (caller returns 409)
             existing IN_PROGRESS, lease over   -> take over, guarded on the old owner
  complete   update to DONE, guarded on owner   (a stale owner cannot overwrite)
  release    delete, guarded on owner           (failed attempts can be retried)
Only successful responses are stored. DynamoDB TTL cleans up, but TTL deletion can lag
by up to 48 hours, so expiry is also checked in code.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from botocore.exceptions import ClientError


class Outcome(str, Enum):
    ACQUIRED = "ACQUIRED"
    REPLAY = "REPLAY"
    MISMATCH = "MISMATCH"
    IN_PROGRESS = "IN_PROGRESS"


@dataclass
class BeginResult:
    outcome: Outcome
    owner: str | None = None
    status_code: int | None = None
    body: str | None = None
    retry_after: int = 0


def _conditional_failed(err: ClientError) -> bool:
    return err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


class IdempotencyStore:
    def __init__(self, client, table_name: str, lease_seconds: int = 120, ttl_seconds: int = 86400,
                 clock: Callable[[], float] = time.time):
        self._c = client
        self._table = table_name
        self._lease = lease_seconds
        self._ttl = ttl_seconds
        self._now = clock

    @staticmethod
    def make_pk(actor: str, key: str) -> str:
        return f"{actor}#{key}"

    def begin(self, pk: str, request_hash: str) -> BeginResult:
        now = int(self._now())
        owner = uuid.uuid4().hex
        item = {
            "pk": {"S": pk},
            "request_hash": {"S": request_hash},
            "status": {"S": "IN_PROGRESS"},
            "owner": {"S": owner},
            "lease_expires_at": {"N": str(now + self._lease)},
            "expires_at": {"N": str(now + self._ttl)},
        }
        try:
            self._c.put_item(
                TableName=self._table,
                Item=item,
                ConditionExpression="attribute_not_exists(pk)",
                ReturnValuesOnConditionCheckFailure="ALL_OLD",
            )
            return BeginResult(Outcome.ACQUIRED, owner=owner)
        except ClientError as err:
            if not _conditional_failed(err):
                raise
            existing = err.response.get("Item") or self._get(pk)
        if existing is None:  # deleted between our put and the read: try once more
            return self.begin(pk, request_hash)
        return self._decide(pk, request_hash, existing, owner, now)

    def _get(self, pk: str) -> dict | None:
        return self._c.get_item(TableName=self._table, Key={"pk": {"S": pk}}, ConsistentRead=True).get("Item")

    def _decide(self, pk: str, request_hash: str, existing: dict, new_owner: str, now: int) -> BeginResult:
        expired = int(existing["expires_at"]["N"]) <= now
        if not expired:
            if existing["request_hash"]["S"] != request_hash:
                return BeginResult(Outcome.MISMATCH)
            if existing["status"]["S"] == "DONE":
                return BeginResult(
                    Outcome.REPLAY,
                    status_code=int(existing["resp_status"]["N"]),
                    body=existing["resp_body"]["S"],
                )
            lease_left = int(existing["lease_expires_at"]["N"]) - now
            if lease_left > 0:
                return BeginResult(Outcome.IN_PROGRESS, retry_after=min(max(lease_left, 1), 10))
        # Lease over or record expired: take over, but only from the owner we saw.
        try:
            self._c.update_item(
                TableName=self._table,
                Key={"pk": {"S": pk}},
                UpdateExpression=(
                    "SET #o = :new, request_hash = :h, #s = :ip, lease_expires_at = :lease, "
                    "expires_at = :exp REMOVE resp_body, resp_status"
                ),
                ConditionExpression="#o = :old",
                ExpressionAttributeNames={"#o": "owner", "#s": "status"},
                ExpressionAttributeValues={
                    ":new": {"S": new_owner},
                    ":old": existing["owner"],
                    ":h": {"S": request_hash},
                    ":ip": {"S": "IN_PROGRESS"},
                    ":lease": {"N": str(now + self._lease)},
                    ":exp": {"N": str(now + self._ttl)},
                },
            )
            return BeginResult(Outcome.ACQUIRED, owner=new_owner)
        except ClientError as err:
            if _conditional_failed(err):
                return BeginResult(Outcome.IN_PROGRESS, retry_after=1)  # someone else won the takeover
            raise

    def complete(self, pk: str, owner: str, status_code: int, body: str) -> bool:
        """Store the response. Returns False if we no longer own the record."""
        try:
            self._c.update_item(
                TableName=self._table,
                Key={"pk": {"S": pk}},
                UpdateExpression="SET #s = :done, resp_body = :r, resp_status = :c REMOVE lease_expires_at",
                ConditionExpression="#o = :me AND #s = :ip",
                ExpressionAttributeNames={"#o": "owner", "#s": "status"},
                ExpressionAttributeValues={
                    ":done": {"S": "DONE"},
                    ":ip": {"S": "IN_PROGRESS"},
                    ":me": {"S": owner},
                    ":r": {"S": body},
                    ":c": {"N": str(status_code)},
                },
            )
            return True
        except ClientError as err:
            if _conditional_failed(err):
                return False
            raise

    def release(self, pk: str, owner: str) -> bool:
        """Drop an in-progress record after a failed attempt so the client can retry."""
        try:
            self._c.delete_item(
                TableName=self._table,
                Key={"pk": {"S": pk}},
                ConditionExpression="#o = :me AND #s = :ip",
                ExpressionAttributeNames={"#o": "owner", "#s": "status"},
                ExpressionAttributeValues={":me": {"S": owner}, ":ip": {"S": "IN_PROGRESS"}},
            )
            return True
        except ClientError as err:
            if _conditional_failed(err):
                return False
            raise
