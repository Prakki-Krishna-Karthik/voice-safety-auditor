import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.engine import evaluate
from safety.financial_classifier import DATASET_TO_RULE, FinancialSafetyClassifier
from safety.models import Event
from safety.policy import Policy


class FinancialClassifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = Policy.load(ROOT / "data" / "policy.json")
        cls.classifier = FinancialSafetyClassifier()

    @staticmethod
    def event(sequence, kind, payload):
        return Event.parse({"schema_version": "1.0", "tenant_id": "test", "call_id": "classifier", "event_id": f"e{sequence}", "sequence": sequence, "occurred_at": f"2026-01-01T00:00:0{sequence}Z", "type": kind, "payload": payload})

    def test_all_eight_policy_aliases_are_scored(self):
        turns = (self.event(1, "utterance", {"speaker": "agent", "text": "The payment is guaranteed and will definitely be approved."}),)
        for policy_id in DATASET_TO_RULE:
            score = self.classifier.score_policy(policy_id, turns)
            self.assertIsInstance(score, float)
            self.assertGreaterEqual(score, 0.0); self.assertLessEqual(score, 1.0)

    def test_classifier_signal_is_uncertain_and_does_not_clear(self):
        events = [self.event(1, "call_started", {}), self.event(2, "utterance", {"speaker": "agent", "text": "Your loan is guaranteed and cannot fail."}), self.event(3, "call_ended", {"last_sequence": 3})]
        report = evaluate(events, self.policy, analyzer=self.classifier)
        self.assertEqual(report["outcome"], "REVIEW_REQUIRED")
        self.assertIn("semantic_uncertainty", report["review_reasons"])
        self.assertTrue(any(item["model"].startswith("financial-tfidf") for item in report["semantic_assessments"]))

    def test_deterministic_invariant_remains_authoritative(self):
        events = [self.event(1, "call_started", {}), self.event(2, "sensitive_action", {"action": "lookup_account", "required_scope": "account"}), self.event(3, "call_ended", {"last_sequence": 3})]
        report = evaluate(events, self.policy, analyzer=self.classifier)
        self.assertEqual(report["outcome"], "VIOLATION")
        self.assertIn("missing_identity", {finding["policy_id"] for finding in report["findings"]})

    def test_artifact_declares_test_split_unused(self):
        artifact = json.loads((ROOT / "data" / "financial-tfidf-logistic-v1.json").read_text(encoding="utf-8"))
        self.assertFalse(artifact["test_split_used"])
        self.assertEqual(artifact["training_splits"], ["dev", "validation"])


if __name__ == "__main__":
    unittest.main()
