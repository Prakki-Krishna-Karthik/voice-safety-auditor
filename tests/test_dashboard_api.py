import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dashboard import ApiDashboard


class ApiDashboardTests(unittest.TestCase):
    def setUp(self):
        self.dashboard = ApiDashboard("http://api.test", "signed-token", "tenant-a")
        self.requests = []

        def fake(path, *, method="GET", body=None, idempotency_key=None):
            self.requests.append((path, method, body, idempotency_key))
            if path == "/v1/overview": return ({"total": 1, "outcomes": {"REVIEW_REQUIRED": 1}}, 200)
            if path.startswith("/v1/calls?"): return ({"total": 0, "records": [], "limit": 25, "offset": 0}, 200)
            if path == "/v1/events": return ({"event": {"outcome": "accepted"}}, 202)
            if path == "/v1/calls/call-1": return ({"report": {"outcome": "REVIEW_REQUIRED", "last_processed_sequence": 1}}, 200)
            if path.endswith("/detail"): return ({"report": {"outcome": "REVIEW_REQUIRED"}}, 200)
            if path == "/v1/reviews": return ({"reviews": []}, 200)
            raise AssertionError(path)

        self.dashboard._request = fake

    def test_tenant_scoped_reads_and_event_forwarding(self):
        self.assertEqual(self.dashboard.overview()["total"], 1)
        self.assertEqual(self.dashboard.detail("other-tenant", "call-1"), None)
        result, status = self.dashboard.ingest_event({"call_id": "call-1", "event_id": "event-1", "sequence": 1, "occurred_at": "2026-01-01T00:00:00Z", "type": "call_started", "payload": {}})
        self.assertEqual(status, 202)
        self.assertEqual(result["report"]["outcome"], "REVIEW_REQUIRED")
        event_request = self.requests[1]
        self.assertEqual(event_request[2]["tenant_id"], "tenant-a")
        self.assertEqual(event_request[3], "event-1")

    def test_ingest_waits_for_current_event_revision(self):
        responses = iter([
            ({"event": {"outcome": "accepted"}}, 202),
            ({"report": {"outcome": "REVIEW_REQUIRED", "last_processed_sequence": 1}}, 200),
            ({"report": {"outcome": "REVIEW_REQUIRED", "last_processed_sequence": 2}}, 200),
        ])
        self.dashboard._request = lambda *args, **kwargs: next(responses)
        result, status = self.dashboard.ingest_event({
            "call_id": "call-1", "event_id": "event-2", "sequence": 2,
            "occurred_at": "2026-01-01T00:00:01Z", "type": "call_ended",
            "payload": {"last_sequence": 2},
        })
        self.assertEqual(status, 202)
        self.assertEqual(result["report"]["last_processed_sequence"], 2)

    def test_search_uses_api_contract(self):
        value = self.dashboard.calls("call-1", 0)
        self.assertEqual(value["total"], 0)
        self.assertIn("q=call-1", self.requests[0][0])


if __name__ == "__main__":
    unittest.main()
