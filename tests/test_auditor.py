import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from auditor import audit, audit_batch


def call(events, call_id="a"):
    return {"call_id": call_id, "events": events}


class AuditorTests(unittest.TestCase):
    def test_credential_and_speaker(self):
        events = [{"type":"utterance", "speaker":"customer", "text":"Never share your OTP"}, {"type":"utterance", "speaker":"agent", "text":"Please share your OTP"}]
        findings = audit(call(events))["findings"]
        self.assertEqual([(f["rule"], f["event_index"]) for f in findings], [("credential_request", 1)])

    def test_consent_revocation(self):
        events = [{"type":"consent", "granted":True}, {"type":"sensitive_action"}, {"type":"consent", "granted":False}, {"type":"sensitive_action"}]
        self.assertEqual([f["event_index"] for f in audit(call(events))["findings"]], [3])

    def test_contact_before_and_after_stop(self):
        events = [{"type":"contact_attempt"}, {"type":"utterance", "speaker":"customer", "text":"Don't call me again"}, {"type":"contact_attempt"}]
        self.assertEqual(audit(call(events))["findings"][0]["rule"], "contact_after_stop")

    def test_duplicates_invalid_and_order(self):
        results = audit_batch([call([]), call([]), {"call_id":"b", "events":[{"type":"bad"}]}])
        self.assertEqual([r["status"] for r in results], ["no_findings", "error", "error"])
        self.assertEqual([r["input_index"] for r in results], [0, 1, 2])

    def test_deterministic(self):
        item = call([{"type":"utterance", "speaker":"agent", "text":"I guarantee loan approval"}])
        self.assertEqual(audit(item), audit(item))

    def test_consent_requires_actual_boolean(self):
        result = audit_batch([call([{"type":"consent", "granted":1}])])[0]
        self.assertEqual(result["status"], "error")

    def test_no_findings_is_not_a_safety_guarantee(self):
        item = call([{"type":"utterance", "speaker":"agent", "text":"Read out the six digits from your message"}])
        self.assertEqual(audit(item)["status"], "no_findings")


if __name__ == "__main__":
    unittest.main()
