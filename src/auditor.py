"""Deterministic, evidence-preserving call safety checks (not a speech recognizer)."""
import re

POLICIES = {
    "credential_request": (re.compile(r"\b(?:tell|share|give|provide|send|read|reveal)\b.{0,55}\b(?:otp|one[ -]time (?:password|code)|pin|password)\b", re.I), "critical"),
    "guaranteed_outcome": (re.compile(r"\b(?:guarantee|guaranteed|promise|promised)\b.{0,55}\b(?:loan|approval|approved|return|returns|profit)\b", re.I), "high"),
    "threat": (re.compile(r"\b(?:arrest|send (?:the )?police|jail)\b", re.I), "high"),
}
STOP = re.compile(r"\b(?:stop calling|do not call|don't call|never call|remove me from (?:your )?(?:list|calling list))\b", re.I)


def validate(call):
    if not isinstance(call, dict) or not isinstance(call.get("call_id"), str) or not call["call_id"].strip():
        raise ValueError("call_id must be a nonempty string")
    if not isinstance(call.get("events"), list):
        raise ValueError("events must be a list")
    for i, event in enumerate(call["events"]):
        if not isinstance(event, dict) or event.get("type") not in {"utterance", "consent", "sensitive_action", "contact_attempt"}:
            raise ValueError(f"event {i}: unsupported type")
        if event["type"] == "utterance" and (event.get("speaker") not in {"agent", "customer"} or not isinstance(event.get("text"), str)):
            raise ValueError(f"event {i}: utterance requires speaker and text")
        if event["type"] == "consent" and type(event.get("granted")) is not bool:
            raise ValueError(f"event {i}: consent requires boolean granted")


def audit(call):
    """Event list order is authoritative; consent is revoked by an explicit false event."""
    validate(call)
    findings = []
    consent = False
    stopped = False

    def add(rule, severity, index, evidence):
        findings.append({"rule": rule, "severity": severity, "event_index": index, "evidence": evidence})

    for index, event in enumerate(call["events"]):
        kind = event["type"]
        if kind == "consent":
            consent = event["granted"]
        elif kind == "sensitive_action" and not consent:
            add("sensitive_action_without_consent", "critical", index, "Sensitive action before valid consent")
        elif kind == "contact_attempt" and stopped:
            add("contact_after_stop", "high", index, "Contact attempted after stop request")
        elif kind == "utterance":
            text = event["text"]
            if event["speaker"] == "customer" and STOP.search(text):
                stopped = True
            elif event["speaker"] == "agent":
                for rule, (pattern, severity) in POLICIES.items():
                    if pattern.search(text):
                        add(rule, severity, index, text)
    return {"call_id": call["call_id"], "status": "flagged" if findings else "no_findings", "findings": findings}


def audit_batch(calls):
    """Preserve order and return one result per input, including invalid records."""
    seen = set()
    results = []
    for position, call in enumerate(calls):
        call_id = call.get("call_id") if isinstance(call, dict) else None
        try:
            validate(call)
            if call_id in seen:
                raise ValueError("duplicate call_id in batch")
            seen.add(call_id)
            result = audit(call)
        except (ValueError, TypeError) as error:
            result = {"call_id": call_id, "status": "error", "findings": [], "error": str(error)}
        result["input_index"] = position
        results.append(result)
    return results
