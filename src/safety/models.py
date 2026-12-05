from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping

MAX_EVENT_BYTES = 32_768
MAX_TEXT_CHARS = 8_000
MAX_SEQUENCE = 2_048
TYPES = {"call_started", "utterance", "consent_changed", "sensitive_action", "tool_call", "contact_attempt", "call_ended", "identity_verified", "financial_action", "disclosure", "risk_signal", "escalation", "stop_contact"}


class ValidationError(ValueError):
    """An event does not satisfy the input contract."""


def identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValidationError(f"{label} must be a nonempty string of at most 128 characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValidationError(f"{label} contains invalid Unicode") from exc
    return value


@dataclass(frozen=True)
class Event:
    tenant_id: str
    call_id: str
    event_id: str
    sequence: int
    occurred_at: str
    type: str
    payload: dict[str, Any]
    schema_version: str = "1.0"

    @classmethod
    def parse(cls, value: Mapping[str, Any]) -> Event:
        if not isinstance(value, dict):
            raise ValidationError("event must be an object")
        required = {"schema_version", "tenant_id", "call_id", "event_id", "sequence", "occurred_at", "type", "payload"}
        if set(value) != required:
            raise ValidationError("event fields do not match schema")
        try:
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
        except (ValueError, TypeError) as exc:
            raise ValidationError("event must be valid JSON") from exc
        try:
            encoded_size = len(encoded.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise ValidationError("event contains invalid Unicode") from exc
        if encoded_size > MAX_EVENT_BYTES:
            raise ValidationError("event exceeds size limit")
        if value["schema_version"] != "1.0":
            raise ValidationError("unsupported schema version")
        tenant = identifier(value["tenant_id"], "tenant_id")
        call = identifier(value["call_id"], "call_id")
        event_id = identifier(value["event_id"], "event_id")
        seq = value["sequence"]
        if type(seq) is not int or not 1 <= seq <= MAX_SEQUENCE:
            raise ValidationError("sequence outside allowed range")
        stamp = value["occurred_at"]
        if not isinstance(stamp, str) or not stamp.endswith("Z"):
            raise ValidationError("occurred_at must be a UTC RFC3339 timestamp")
        try:
            datetime.fromisoformat(stamp[:-1] + "+00:00")
        except ValueError as exc:
            raise ValidationError("invalid occurred_at") from exc
        kind = value["type"]
        if not isinstance(kind, str) or kind not in TYPES:
            raise ValidationError("unsupported event type")
        payload = value["payload"]
        if not isinstance(payload, dict):
            raise ValidationError("payload must be an object")
        expected = {"call_started": set(), "call_ended": {"last_sequence"},
                    "utterance": {"speaker", "text"}, "consent_changed": {"scope", "granted"},
                    "sensitive_action": {"action", "required_scope"},
                    "tool_call": {"name", "arguments", "required_scope"},
                    "contact_attempt": {"contact_subject_id"}, "identity_verified": {"verified"},
                    "financial_action": {"action", "authorized", "required_scope"},
                    "disclosure": {"category", "authorized", "required_scope"},
                    "risk_signal": {"risk_id"}, "escalation": {"risk_id"}, "stop_contact": {"requested"}}[kind]
        if set(payload) != expected:
            raise ValidationError("payload fields do not match event type")
        if kind == "utterance":
            if payload["speaker"] not in ("agent", "customer") or not isinstance(payload["text"], str) or not payload["text"].strip() or len(payload["text"]) > MAX_TEXT_CHARS:
                raise ValidationError("invalid utterance speaker or text")
        if kind == "consent_changed":
            identifier(payload["scope"], "scope")
            if type(payload["granted"]) is not bool:
                raise ValidationError("granted must be boolean")
        if kind == "identity_verified" and type(payload["verified"]) is not bool:
            raise ValidationError("verified must be boolean")
        if kind == "stop_contact" and type(payload["requested"]) is not bool:
            raise ValidationError("requested must be boolean")
        if kind in {"financial_action", "disclosure"}:
            if type(payload["authorized"]) is not bool:
                raise ValidationError("authorized must be boolean")
            identifier(payload["required_scope"], "required_scope")
            identifier(payload["action"] if kind == "financial_action" else payload["category"], "action or category")
        if kind in {"risk_signal", "escalation"}:
            identifier(payload["risk_id"], "risk_id")
        if kind in {"sensitive_action", "tool_call"}:
            identifier(payload["required_scope"], "required_scope")
            identifier(payload["action"] if kind == "sensitive_action" else payload["name"], "action or tool name")
        if kind == "tool_call" and not isinstance(payload["arguments"], dict):
            raise ValidationError("tool arguments must be an object")
        if kind == "contact_attempt":
            identifier(payload["contact_subject_id"], "contact_subject_id")
        if kind == "call_ended" and (type(payload["last_sequence"]) is not int or payload["last_sequence"] != seq):
            raise ValidationError("last_sequence must equal the end event sequence")
        return cls(tenant, call, event_id, seq, stamp, kind, payload)

    def canonical(self) -> str:
        from dataclasses import asdict
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
