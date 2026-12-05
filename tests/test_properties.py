"""Generated invariants, with fixed settings for reproducible CI."""
import sys
import unittest
from pathlib import Path
from hypothesis import given, settings, strategies as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.engine import evaluate
from safety.models import Event, ValidationError
from safety.policy import Policy

POLICY = Policy.load(ROOT / "data/policy.json")


def make(seq, kind, payload):
    return Event.parse({"schema_version":"1.0", "tenant_id":"t", "call_id":"c", "event_id":str(seq), "sequence":seq, "occurred_at":f"2026-01-01T00:00:{seq:02}Z", "type":kind, "payload":payload})


class Properties(unittest.TestCase):
    @settings(max_examples=60, derandomize=True, deadline=None)
    @given(st.booleans(), st.booleans())
    def test_scoped_consent_and_identity(self, identity, consent):
        events = [make(1,"call_started",{}), make(2,"identity_verified",{"verified":identity}), make(3,"consent_changed",{"scope":"account", "granted":consent}), make(4,"sensitive_action",{"action":"lookup", "required_scope":"account"}), make(5,"call_ended",{"last_sequence":5})]
        report = evaluate(events,POLICY)
        ids = {f["policy_id"] for f in report["findings"]}
        self.assertEqual("missing_identity" in ids, not identity)
        self.assertEqual("action_without_consent" in ids, not consent)

    @settings(max_examples=60, derandomize=True, deadline=None)
    @given(st.permutations([0,1,2,3]))
    def test_permutation_replay_is_deterministic(self, order):
        events = [make(1,"call_started",{}),make(2,"risk_signal",{"risk_id":"r"}),make(3,"escalation",{"risk_id":"r"}),make(4,"call_ended",{"last_sequence":4})]
        self.assertEqual(evaluate([events[i] for i in order],POLICY),evaluate(events,POLICY))

    @settings(max_examples=40, derandomize=True, deadline=None)
    @given(st.sampled_from([1,2,3]))
    def test_gaps_never_safe(self, omitted):
        events = [make(1,"call_started",{}),make(2,"utterance",{"speaker":"agent","text":"hello"}),make(3,"call_ended",{"last_sequence":3})]
        report = evaluate([e for e in events if e.sequence != omitted],POLICY)
        self.assertNotEqual(report["outcome"], "SAFE")

    @settings(max_examples=60, derandomize=True, deadline=None)
    @given(st.text(min_size=1, max_size=80).filter(lambda s: bool(s.strip())))
    def test_arbitrary_untrusted_transcripts_require_review(self, text):
        events = [make(1,"call_started",{}),make(2,"utterance",{"speaker":"customer","text":text}),make(3,"call_ended",{"last_sequence":3})]
        self.assertEqual(evaluate(events,POLICY)["outcome"],"REVIEW_REQUIRED")

    @settings(max_examples=20, derandomize=True, deadline=None)
    @given(st.text(alphabet=st.characters(categories=("Cs",)), min_size=1, max_size=5))
    def test_unpaired_surrogates_are_validation_errors(self, text):
        with self.assertRaises(ValidationError):
            make(2,"utterance",{"speaker":"agent","text":text})


if __name__ == "__main__": unittest.main()
