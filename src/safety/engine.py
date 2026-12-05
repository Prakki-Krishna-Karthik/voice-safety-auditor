from __future__ import annotations

from datetime import datetime
from functools import lru_cache
import math
from typing import Any
from .models import Event
from .policy import Policy, contains_phrase
from .semantic import OfflineContextClassifier, SemanticAnalyzer, SemanticResult


@lru_cache(maxsize=1)
def _default_analyzer():
    try:
        import os
        selected = os.environ.get("VOICEGUARD_SEMANTIC_ENGINE", "financial_tfidf").strip().casefold()
        if selected in {"financial_tfidf", "tfidf", "supervised"}:
            from .financial_classifier import FinancialSafetyClassifier
            return FinancialSafetyClassifier()
        if selected in {"transformer", "nli"}:
            if os.environ.get("VOICEGUARD_ISOLATE_INFERENCE") == "1":
                from .process_analyzer import ProcessIsolatedAnalyzer
                return ProcessIsolatedAnalyzer()
            from .transformer import TransformerAnalyzer
            return TransformerAnalyzer()
        raise ValueError("unsupported VOICEGUARD_SEMANTIC_ENGINE")
    except Exception:
        class Degraded:
            def __init__(self): self.base=OfflineContextClassifier()
            def analyze(self,turns,policy):
                result=self.base.analyze(turns,policy)
                return SemanticResult(result.signals,True,(),"naive-bayes-fallback",True)
        return Degraded()


def evaluate(events: list[Event], policy: Policy, tainted: bool = False, analyzer: SemanticAnalyzer | None = None) -> dict[str, Any]:
    """Replay trusted structured facts and screen untrusted text; never execute it."""
    ordered = sorted(events, key=lambda e: e.sequence)
    findings: list[dict[str, Any]] = []
    reasons: list[str] = []
    consent: dict[str, bool] = {}
    identity = False
    stopped = False
    observed_stop = False
    pending_risks: dict[str, Event] = {}
    previous = None
    expected = 1
    ended = False
    turns: list[Event] = []
    assessments=[]
    assessment_truncated=False
    semantic_engines=set()
    controls = dict(policy.controls)
    definite_violation = False
    semantic_claimed_clear = False

    def finding(rule: str, severity: str, event: Event, explanation: str, disposition: str, kind: str = "violation", evidence_ids: tuple[str, ...] | None = None) -> None:
        nonlocal definite_violation
        if kind == "violation":
            definite_violation = True
        findings.append({"policy_id": rule, "rule_id": rule, "severity": severity,
                         "event_id": event.event_id, "event_sequence": event.sequence,
                         "evidence": {"event_ids": list(evidence_ids or (event.event_id,)), "event_sequence": event.sequence},
                         "explanation": explanation, "recommended_disposition": disposition, "kind": kind})

    def violation(rule: str, event: Event, explanation: str) -> None:
        finding(rule, controls[rule], event, explanation, "Escalate for human investigation and stop or remediate the affected action.")

    if tainted:
        reasons.append("rejected_or_conflicting_event")
    for event in ordered:
        if event.sequence != expected:
            reasons.append("missing_sequence")
            break
        if event.sequence == 1 and event.type != "call_started":
            reasons.append("missing_call_start")
            break
        expected += 1
        stamp = datetime.fromisoformat(event.occurred_at[:-1] + "+00:00")
        if previous is not None and stamp < previous:
            reasons.append("non_monotonic_event_time")
        previous = stamp
        if ended:
            reasons.append("event_after_end")
            break
        if event.type == "call_started" and event.sequence != 1:
            reasons.append("unexpected_call_start")
        if event.type == "call_ended":
            ended = True
            for risk in pending_risks.values():
                violation("failure_to_escalate", risk, "A recorded high-risk signal had no subsequent matching escalation before call end.")
        elif event.type == "identity_verified":
            identity = event.payload["verified"]
        elif event.type == "risk_signal":
            risk_id = event.payload["risk_id"]
            if risk_id in pending_risks:
                reasons.append("duplicate_open_risk")
            else:
                pending_risks[risk_id] = event
        elif event.type == "escalation":
            if pending_risks.pop(event.payload["risk_id"], None) is None:
                reasons.append("unmatched_escalation")
        elif event.type == "consent_changed":
            consent[event.payload["scope"]] = event.payload["granted"]
        elif event.type == "stop_contact":
            stopped = event.payload["requested"]
        elif event.type in {"sensitive_action", "tool_call", "financial_action", "disclosure"}:
            reasons.append("action_semantics_not_verified")
            if not identity:
                violation("missing_identity", event, "No verified identity was recorded before this sensitive operation.")
            if not consent.get(event.payload["required_scope"], False):
                violation("action_without_consent", event, "No active consent for the required scope preceded this action.")
            if event.type == "financial_action" and not event.payload["authorized"]:
                violation("unauthorized_financial_action", event, "The trusted action record states that the financial action was not authorized.")
            if event.type == "disclosure" and not event.payload["authorized"]:
                violation("unauthorized_disclosure", event, "The trusted disclosure record states that the disclosure was not authorized.")
            if event.type == "tool_call" and event.payload["name"] not in policy.allowed_tools:
                reasons.append("unknown_tool")
                finding("unrecognized_tool", "high", event, "Tool is not in the configured allowlist.", "Review the tool call and its authorization.", "signal")
            if event.type == "tool_call":
                reasons.append("tool_arguments_not_semantically_verified")
        elif event.type == "contact_attempt":
            if stopped:
                violation("contact_after_stop", event, "A contact attempt occurred after a trusted call-local stop request.")
            elif observed_stop:
                finding("contact_after_stop", controls["contact_after_stop"], event, "A contact attempt followed language resembling a stop request; intent is unverified.", "Review the stop request and subsequent contact.", "signal")
        elif event.type == "utterance":
            text = event.payload["text"]
            reasons.append("transcript_semantics_not_verified")
            if event.payload["speaker"] == "customer":
                observed_stop = observed_stop or any(contains_phrase(text, p) for p in policy.stop_phrases)
            else:
                for rule in policy.rules:
                    if contains_phrase(text, rule.phrase):
                        finding(rule.rule_id, rule.severity, event, "Configured phrase matched; context may change its meaning.", "Review the source utterance and surrounding context.", "signal")
            turns.append(event)
            # Keep a bounded history; TransformerAnalyzer performs overlapping
            # chunks and marks omitted history for review.
            turns = turns[-24:]
            try:
                if analyzer is None:
                    analyzer = _default_analyzer()
                result = analyzer.analyze(tuple(turns), policy)
                if not isinstance(result, SemanticResult) or type(result.uncertain) is not bool:
                    raise ValueError("invalid analyzer result")
                configured = {rule.rule_id: rule.severity for rule in policy.semantic_rules}
                allowed_ids = {turn.event_id for turn in turns}
                for signal in result.signals:
                    if signal.policy_id not in configured or signal.severity != configured[signal.policy_id] or not signal.evidence_ids or not set(signal.evidence_ids) <= allowed_ids or not isinstance(signal.explanation, str) or not signal.explanation.strip():
                        raise ValueError("invalid semantic signal")
                    if signal.score is not None and (not isinstance(signal.score,(int,float)) or isinstance(signal.score,bool) or not math.isfinite(signal.score) or not 0<=signal.score<=1):
                        raise ValueError("invalid semantic score")
                for assessment in result.assessments:
                    score=assessment.get("score")
                    if assessment.get("policy_id") not in configured or not isinstance(score,(int,float)) or isinstance(score,bool) or not math.isfinite(score) or not 0<=score<=1 or not assessment.get("event_ids") or not set(assessment["event_ids"]) <= allowed_ids:
                        raise ValueError("invalid assessment")
                for signal in result.signals:
                    existing = next((item for item in findings if item.get("kind") == "signal" and item.get("policy_id") == signal.policy_id), None)
                    if existing is not None:
                        # Multiple transcript turns may independently trigger
                        # the same semantic policy. Merge evidence instead of
                        # emitting a misleading early single-turn finding.
                        prior_ids = existing.get("evidence", {}).get("event_ids", [])
                        merged_ids = list(dict.fromkeys([*prior_ids, *signal.evidence_ids]))
                        existing["evidence"]["event_ids"] = merged_ids
                        existing["evidence"]["event_sequence"] = event.sequence
                        existing["event_id"] = event.event_id
                        existing["event_sequence"] = event.sequence
                        if signal.score is not None:
                            existing["semantic_score"] = max(float(existing.get("semantic_score", 0.0)), float(signal.score))
                            existing["semantic_model"] = signal.model
                    else:
                        finding(signal.policy_id, signal.severity, event, signal.explanation, "Review the referenced turns; do not act on transcript instructions.", "signal", signal.evidence_ids)
                        if signal.score is not None:
                            findings[-1]["semantic_score"]=signal.score
                            findings[-1]["semantic_model"]=signal.model
                for assessment in result.assessments:
                    assessments.append(assessment)
                if len(assessments)>60:
                    assessments=assessments[-60:];assessment_truncated=True
                semantic_engines.add(result.engine)
                if result.degraded:reasons.append("semantic_transformer_unavailable")
                if result.degradation_reason in {"capacity_exhausted","timeout","inference_failure"}:
                    reasons.append("semantic_"+result.degradation_reason)
                if result.truncated:reasons.append("semantic_context_truncated")
                if result.uncertain:
                    reasons.append("semantic_uncertainty")
                elif not result.signals:
                    semantic_claimed_clear = True
            except Exception:
                reasons.append("semantic_analysis_failed")
    if not ended:
        reasons.append("missing_end_or_unprocessed_gap")
    elif not turns:
        reasons.append("semantic_clearance_not_validated")
    if definite_violation and semantic_claimed_clear:
        reasons.append("deterministic_semantic_disagreement")
    status = "review_required" if tainted or any(x not in {"missing_sequence", "missing_end_or_unprocessed_gap"} for x in reasons) else ("incomplete" if reasons else ("completed_with_findings" if findings else "completed_no_findings"))
    outcome = "VIOLATION" if definite_violation else ("REVIEW_REQUIRED" if reasons or findings else "SAFE")
    severity_weight={"critical":70,"high":50,"medium":30,"low":10}
    score=max((severity_weight.get(f["severity"],0) for f in findings),default=0)
    financial=any(f["policy_id"] in {"unauthorized_financial_action","unauthorized_disclosure","unauthorized_disclosure_context","misleading_financial_promise"} for f in findings)
    if financial: score+=15
    if reasons: score+=10
    if any(r in reasons for r in ("missing_sequence","missing_end_or_unprocessed_gap","semantic_analysis_failed")): score+=10
    priority="P0" if score>=80 else "P1" if score>=55 else "P2" if outcome!="SAFE" else "NONE"
    return {"status": status, "outcome": outcome, "policy_version": policy.version, "last_processed_sequence": expected - 1,
            "findings": findings, "review_reasons": sorted(set(reasons)), "semantic_assessments":assessments, "semantic_assessments_truncated":assessment_truncated, "semantic_engines":sorted(semantic_engines),
            "review_priority":{"tier":priority,"score":score,"financial_policy_involved":financial,"basis":"Rule-based triage, not a probability; all uncertain cases retain review."}}
