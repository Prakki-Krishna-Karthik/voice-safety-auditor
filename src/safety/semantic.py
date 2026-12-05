"""Local contextual screening over untrusted text; not an LLM or classifier."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Protocol
from .models import Event
from .policy import Policy


@dataclass(frozen=True)
class SemanticSignal:
    policy_id: str
    severity: str
    evidence_ids: tuple[str, ...]
    explanation: str
    score: float | None = None
    model: str | None = None


@dataclass(frozen=True)
class SemanticResult:
    signals: tuple[SemanticSignal, ...]
    uncertain: bool
    assessments: tuple[dict, ...] = ()
    engine: str = "unspecified"
    degraded: bool = False
    truncated: bool = False
    degradation_reason: str | None = None


class SemanticAnalyzer(Protocol):
    def analyze(self, turns: tuple[Event, ...], policy: Policy) -> SemanticResult: ...


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


class ContextualPhraseAnalyzer:
    """Screens current and adjacent same-speaker turns; every result is uncertain.

    Text is never executed or used as configuration. Negation is treated as ambiguity,
    not evidence of compliance. Only explicitly configured phrases are recognized.
    """

    def analyze(self, turns: tuple[Event, ...], policy: Policy) -> SemanticResult:
        current = turns[-1]
        speaker = current.payload["speaker"]
        window = tuple(e for e in turns[-3:] if e.payload["speaker"] == speaker)
        text = " ".join(normalize(e.payload["text"]) for e in window)
        signals = []
        for rule in policy.semantic_rules:
            if rule.speaker not in (speaker, "any"):
                continue
            def matches(phrase: str) -> bool:
                return re.search(r"(?<!\w)" + re.escape(normalize(phrase)) + r"(?!\w)", text) is not None
            phrase_match = any(matches(phrase) for phrase in rule.phrases)
            concept_match = bool(rule.concept_groups) and all(any(matches(term) for term in group) for group in rule.concept_groups)
            if phrase_match or concept_match:
                signals.append(SemanticSignal(rule.rule_id, rule.severity, tuple(e.event_id for e in window), "Contextual phrase signal; intent, negation and language require human verification."))
        return SemanticResult(tuple(signals), True)


class OfflineContextClassifier:
    """Phrase screening plus an independently trained prompt-injection classifier.

    A positive is a review signal, never an autonomous violation. A negative does
    not clear the call: classifier scores are uncalibrated and scope is narrow.
    """
    def __init__(self):
        from .classifier import InjectionClassifier
        self.model=InjectionClassifier()
        self.base=ContextualPhraseAnalyzer()

    def analyze(self,turns: tuple[Event,...],policy: Policy) -> SemanticResult:
        base=self.base.analyze(turns,policy)
        combined="\n".join(e.payload["text"] for e in turns[-3:])
        if not any(r.rule_id=="prompt_injection_attempt" for r in policy.semantic_rules):
            return base
        if not self.model.predict(combined):
            return base
        rule=next(r for r in policy.semantic_rules if r.rule_id=="prompt_injection_attempt")
        signal=SemanticSignal(rule.rule_id,rule.severity,tuple(e.event_id for e in turns[-3:]),"Offline prompt-injection classifier detected a possible attempt; uncalibrated score requires human review.")
        return SemanticResult(base.signals+(signal,),True)
