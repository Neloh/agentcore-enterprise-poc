from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    table_name: str = field(default_factory=lambda: os.environ.get("TABLE_NAME", ""))
    runtime_arn: str = field(default_factory=lambda: os.environ.get("RUNTIME_ARN", ""))
    runtime_qualifier: str = field(default_factory=lambda: os.environ.get("RUNTIME_QUALIFIER", "live"))
    lease_seconds: int = field(default_factory=lambda: _int("LEASE_SECONDS", 120))
    record_ttl_seconds: int = field(default_factory=lambda: _int("RECORD_TTL_SECONDS", 86400))
    max_message_chars: int = field(default_factory=lambda: _int("MAX_MESSAGE_CHARS", 4000))
    max_body_bytes: int = field(default_factory=lambda: _int("MAX_BODY_BYTES", 16384))
    max_response_bytes: int = field(default_factory=lambda: _int("MAX_RESPONSE_BYTES", 200000))
    invoke_attempts: int = field(default_factory=lambda: _int("INVOKE_ATTEMPTS", 3))
    # Stop retrying when less than this much Lambda time remains.
    allowed_origin: str = field(default_factory=lambda: os.environ.get("ALLOWED_ORIGIN", ""))
    min_remaining_ms: int = field(default_factory=lambda: _int("MIN_REMAINING_MS", 6000))
