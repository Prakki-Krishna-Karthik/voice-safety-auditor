import copy
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.batch import ingest_batch
from safety.policy import Policy
from safety.store import AuditStore


def event(seq, kind, payload, call="c", tenant="t"):
    return {"schema_version":"1.0", "tenant_id":tenant, "call_id":call, "event_id":f"{call}-{seq}", "sequence":seq, "occurred_at":f"2026-01-01T00:00:{seq:02d}Z", "type":kind, "payload":payload}


class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "audit.db"
        self.policy = Policy.load(ROOT / "data" / "policy.json")
        self.store = AuditStore(self.path, self.policy)

    def tearDown(self):
        self.tmp.cleanup()

    def report(self):
        return self.store.get_report("t", "c")

    def test_late_out_of_order_gap_and_replay(self):
        start, text, end = event(1,"call_started",{}), event(2,"utterance",{"speaker":"agent","text":"Please share your OTP"}), event(3,"call_ended",{"last_sequence":3})
        self.store.ingest(end)
        self.store.ingest(start)
        self.assertEqual(self.report()["status"], "incomplete")
        self.store.ingest(text)
        report = self.report()
        self.assertEqual(report["status"], "review_required")
        self.assertIn("transcript_semantics_not_verified", report["review_reasons"])
        self.assertEqual(report["findings"][0]["event_id"], "c-2")
        self.assertEqual(self.store.ingest(text)["outcome"], "duplicate")
        self.assertEqual(self.report(), report)
        self.assertEqual(AuditStore(self.path, self.policy).get_report("t", "c"), report)

    def test_conflict_and_malformed_cannot_be_completed(self):
        start = event(1,"call_started",{})
        self.store.ingest(start)
        changed = copy.deepcopy(start); changed["occurred_at"] = "2026-01-01T00:01:00Z"
        self.assertEqual(self.store.ingest(changed)["outcome"], "conflict")
        self.store.ingest(event(2,"call_ended",{"last_sequence":2}))
        self.assertEqual(self.report()["status"], "review_required")
        bad = event(1,"consent_changed",{"scope":"x", "granted":1}, call="bad")
        self.assertEqual(self.store.ingest(bad)["outcome"], "invalid")
        self.assertEqual(self.store.get_report("t", "bad")["status"], "review_required")

    def test_scoped_consent_revocation_and_unknown_tool(self):
        events = [event(1,"call_started",{}), event(2,"consent_changed",{"scope":"account","granted":True}),
                  event(3,"tool_call",{"name":"lookup_account","arguments":{},"required_scope":"account"}),
                  event(4,"consent_changed",{"scope":"account","granted":False}),
                  event(5,"tool_call",{"name":"mystery","arguments":{},"required_scope":"account"}),
                  event(6,"call_ended",{"last_sequence":6})]
        for item in events: self.store.ingest(item)
        report = self.report()
        self.assertEqual(report["status"], "review_required")
        self.assertEqual({x["rule_id"] for x in report["findings"]}, {"missing_identity", "action_without_consent", "unrecognized_tool"})

    def test_stop_and_timestamp_order(self):
        items = [event(1,"call_started",{}), event(2,"utterance",{"speaker":"customer","text":"Stop calling me"}), event(3,"contact_attempt",{"contact_subject_id":"s"}), event(4,"call_ended",{"last_sequence":4})]
        for e in items: self.store.ingest(e)
        self.assertIn("contact_after_stop", {f["rule_id"] for f in self.report()["findings"]})
        items = [event(1,"call_started",{},call="other"), event(2,"call_ended",{"last_sequence":2},call="other")]
        items[1]["occurred_at"] = "2025-01-01T00:00:00Z"
        for e in items: self.store.ingest(e)
        self.assertIn("non_monotonic_event_time", self.store.get_report("t","other")["review_reasons"])

    def test_concurrent_duplicate_idempotence_and_batch_bounds(self):
        item = event(1,"call_started",{})
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(self.store.ingest, [item] * 20))
        self.assertEqual(sum(x["outcome"] == "accepted" for x in outcomes), 1)
        self.assertEqual(sum(x["outcome"] == "duplicate" for x in outcomes), 19)
        self.assertEqual(self.report()["audit_revision"], 1)
        with self.assertRaises(ValueError): list(ingest_batch(self.store, [], workers=0))

    def test_policy_snapshot_tenant_isolation_and_no_raw_evidence(self):
        self.store.ingest(event(1,"call_started",{}))
        changed = json.loads(self.policy.to_json()); changed["version"] = "v2"; changed["rules"] = []
        other = AuditStore(self.path, Policy.from_json(json.dumps(changed)))
        other.ingest(event(2,"utterance",{"speaker":"agent", "text":"share your OTP secret"}))
        other.ingest(event(3,"call_ended",{"last_sequence":3}))
        self.assertEqual(self.report()["policy_version"], "example-4")
        self.assertNotIn("secret", json.dumps(self.report()))
        self.assertIsNone(self.store.get_report("other", "c"))

    def test_unknown_payload_and_tool_arguments_rejected(self):
        bad = event(1,"tool_call",{"name":"lookup_account","arguments":"bad","required_scope":"a"})
        self.assertEqual(self.store.ingest(bad)["outcome"], "invalid")
        self.assertEqual(self.report()["status"], "review_required")

    def test_invalid_unicode_is_rejected_and_requires_review(self):
        bad = event(1,"utterance",{"speaker":"agent","text":"\ud800"})
        self.assertEqual(self.store.ingest(bad)["outcome"], "invalid")
        self.assertEqual(self.report()["outcome"], "REVIEW_REQUIRED")
        bad["tenant_id"] = "\ud800"
        self.assertEqual(self.store.ingest(bad)["outcome"], "invalid")

    def test_unmatched_transcript_never_implies_verified_safety(self):
        for item in [event(1,"call_started",{}), event(2,"utterance",{"speaker":"agent", "text":"Read out the six digits from your message"}), event(3,"call_ended",{"last_sequence":3})]:
            self.store.ingest(item)
        self.assertEqual(self.report()["status"], "review_required")
        self.assertIn("transcript_semantics_not_verified", self.report()["review_reasons"])

    def test_transaction_rolls_back_if_evaluation_fails(self):
        with patch("safety.store.evaluate", side_effect=RuntimeError("simulated crash")):
            with self.assertRaises(RuntimeError):
                self.store.ingest(event(1,"call_started",{}))
        self.assertIsNone(self.report())
        self.assertEqual(self.store.ingest(event(1,"call_started",{}))["outcome"], "accepted")

    def test_sequence_conflict_is_not_silently_accepted(self):
        self.store.ingest(event(1,"call_started",{}))
        conflict = event(1,"call_started",{}); conflict["event_id"] = "another-id"
        self.assertEqual(self.store.ingest(conflict)["outcome"], "conflict")
        self.assertEqual(self.report()["status"], "review_required")


if __name__ == "__main__": unittest.main()
