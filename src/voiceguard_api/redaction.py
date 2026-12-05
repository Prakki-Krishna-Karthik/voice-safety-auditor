from __future__ import annotations

import re
from typing import Any


_SECRET_PATTERNS = (
    (re.compile(r"(?i)\b(otp|one[- ]time password|pin|password|passcode)\s*[:=]?\s*[A-Za-z0-9-]{3,}") , r"\1=[REDACTED]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[CARD_REDACTED]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[ID_REDACTED]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]+"), "Bearer [REDACTED]"),
)
_SENSITIVE_KEYS = {"password", "passcode", "pin", "otp", "secret", "token", "authorization", "card_number", "account_number"}


def redact_text(value: str) -> str:
    result = value
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {str(key): "[REDACTED]" if str(key).casefold() in _SENSITIVE_KEYS else redact(item) for key, item in value.items()}
    return value
