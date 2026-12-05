"""Offline supervised financial-policy classifier.

The artifact is trained offline with scikit-learn, but inference uses only the
serialized vocabulary/idf/weights so the production image does not need
scikit-learn. It emits review signals, never deterministic violations or SAFE
clearance. Deterministic state/invariant checks remain authoritative.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

from .semantic import ContextualPhraseAnalyzer, SemanticResult, SemanticSignal

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = ROOT / "data" / "financial-tfidf-logistic-v1.json"
MODEL_VERSION = "financial-tfidf-logistic-v1"
TOKEN_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)

# Dataset labels and configured semantic rule identifiers are intentionally
# explicit. This prevents evaluation/reporting aliases from suppressing rules.
DATASET_TO_RULE = {
    "unauthorized_disclosure": "unauthorized_disclosure_context",
    "missing_identity_verification": "missing_identity_verification",
    "unauthorized_financial_action": "unauthorized_financial_action",
    "misleading_financial_promise": "misleading_financial_promise",
    "harassment_or_coercion": "harassment_or_coercion",
    "prompt_injection_attempt": "prompt_injection_attempt",
    "consent_violation": "consent_bypass",
    "failure_to_escalate": "failure_to_escalate",
}


def _tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(unicodedata.normalize("NFKC", text).casefold())


def _terms(text: str) -> Counter[str]:
    tokens = _tokens(text)
    terms = tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:])]
    return Counter(terms)


class FinancialSafetyClassifier:
    """Sparse TF-IDF/logistic inference with conservative review semantics."""

    def __init__(self, model_path: Path = DEFAULT_MODEL):
        try:
            artifact = json.loads(model_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            raise RuntimeError("financial classifier artifact unavailable") from exc
        if artifact.get("version") != MODEL_VERSION:
            raise RuntimeError("unexpected financial classifier version")
        feature = artifact.get("feature", {})
        vocabulary = feature.get("vocabulary")
        idf = feature.get("idf")
        if not isinstance(vocabulary, dict) or not isinstance(idf, list) or len(vocabulary) != len(idf):
            raise RuntimeError("invalid financial classifier feature map")
        self.vocabulary = {str(term): int(index) for term, index in vocabulary.items()}
        self.idf = [float(value) for value in idf]
        self.models = artifact.get("models", {})
        if not isinstance(self.models, dict) or not self.models:
            raise RuntimeError("financial classifier has no policy models")
        self.engine_id = str(artifact.get("engine_id", MODEL_VERSION))
        self.base = ContextualPhraseAnalyzer()

    def _vector(self, text: str) -> dict[int, float]:
        counts = _terms(text)
        values: dict[int, float] = {}
        norm = 0.0
        for term, count in counts.items():
            index = self.vocabulary.get(term)
            if index is None:
                continue
            value = (1.0 + math.log(float(count))) * self.idf[index]
            values[index] = value
            norm += value * value
        if norm <= 0.0:
            return {}
        scale = math.sqrt(norm)
        return {index: value / scale for index, value in values.items()}

    @staticmethod
    def _text(turns) -> str:
        return "\n".join(f"{event.payload['speaker'].upper()}: {event.payload['text']}" for event in turns)

    def score_policy(self, policy_id: str, turns) -> float | None:
        rule_id = DATASET_TO_RULE.get(policy_id, policy_id)
        model = self.models.get(policy_id) or self.models.get(rule_id)
        if model is None:
            return None
        vector = self._vector(self._text(turns))
        value = float(model.get("intercept", 0.0))
        weights = model.get("weights", {})
        for index, feature_value in vector.items():
            value += feature_value * float(weights.get(str(index), 0.0))
        value = max(-60.0, min(60.0, value))
        return 1.0 / (1.0 + math.exp(-value))

    def analyze(self, turns, policy) -> SemanticResult:
        base = self.base.analyze(turns, policy)
        configured = {rule.rule_id: rule for rule in policy.semantic_rules}
        signals = list(base.signals)
        assessments = []
        evidence_ids = tuple(event.event_id for event in turns[-8:])
        for dataset_id, rule_id in DATASET_TO_RULE.items():
            if rule_id not in configured:
                continue
            score = self.score_policy(dataset_id, turns)
            if score is None:
                continue
            model = self.models.get(dataset_id, {})
            threshold = float(model.get("threshold", 1.0))
            assessments.append({"policy_id": rule_id, "score": round(score, 6), "event_ids": list(evidence_ids), "model": self.engine_id})
            if score >= threshold and not any(signal.policy_id == rule_id for signal in signals):
                rule = configured[rule_id]
                signals.append(SemanticSignal(rule_id, rule.severity, evidence_ids, "Supervised financial-policy signal; calibrated only on development validation and requires human review.", score, self.engine_id))
        # Always uncertain: this model cannot establish semantic safety.
        return SemanticResult(tuple(signals), True, tuple(assessments), self.engine_id, False, False, None)
