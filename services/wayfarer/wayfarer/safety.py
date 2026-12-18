"""Input hygiene: remove card numbers before anything stores or processes the text."""

from __future__ import annotations

import re

_PAN_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
REDACTION = "[card number removed]"


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def redact_pan(text: str) -> tuple[str, bool]:
    """Replace Luhn-valid 13-19 digit sequences. Returns (clean_text, was_redacted)."""
    found = False

    def sub(match: re.Match) -> str:
        nonlocal found
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            found = True
            return REDACTION
        return match.group(0)

    return _PAN_CANDIDATE.sub(sub, text), found
