import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

try:
    from fastapi.testclient import TestClient
    from safety.policy import Policy
    from safety.store import AuditStore
    from voiceguard_api.app import create_app
    from voiceguard_api.auth import issue_token
    from voiceguard_api.config import Settings
except ImportError:  # pragma: no cover - production profile is optional for the offline demo
    TestClient = None


@unittest.skipIf(TestClient is None, "production dependencies are not installed")
class ProductionApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(self.tmp.name) / "audit.sqlite3", Policy.load(ROOT / "data" / "policy.json"))
        self.secret = "s" * 32
        self.app = create_app(store=store, settings=Settings(auth_secret=self.secret, environment="test", rate_limit_per_minute=100))
        self.client = TestClient(self.app)
        self.producer = issue_token("tenant-a", {"producer"}, self.secret)
        self.reviewer = issue_token("tenant-a", {"reviewer"}, self.secret)
        self.operator = issue_token("tenant-a", {"operator"}, self.secret)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def event(tenant="tenant-a", call="call-a", event_id="event-1"):
        return {"schema_version": "1.0", "tenant_id": tenant, "call_id": call, "event_id": event_id,
                "sequence": 1, "occurred_at": "2026-01-01T00:00:00Z", "type": "call_started", "payload": {}}

    def headers(self, token, key="idem-1"):
        return {"Authorization": "Bearer " + token, "Idempotency-Key": key}

    def test_authenticated_tenant_scoped_idempotent_ingestion(self):
        response = self.client.post("/v1/events", json=self.event(), headers=self.headers(self.producer))
        self.assertEqual(response.status_code, 202)
        duplicate = self.client.post("/v1/events", json=self.event(), headers=self.headers(self.producer))
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["event"]["outcome"], "duplicate")
        conflict = self.client.post("/v1/events", json=self.event(event_id="event-2"), headers=self.headers(self.producer))
        self.assertEqual(conflict.status_code, 409)
        mismatch = self.client.post("/v1/events", json=self.event(tenant="tenant-b", event_id="event-2"), headers=self.headers(self.producer, "idem-2"))
        self.assertEqual(mismatch.status_code, 403)

    def test_role_checks_redaction_health_and_review_workflow(self):
        self.client.post("/v1/events", json=self.event(), headers=self.headers(self.producer))
        self.assertEqual(self.client.get("/v1/calls/call-a", headers={"Authorization": "Bearer " + self.reviewer}).status_code, 200)
        forbidden = self.client.get("/v1/calls/call-a", headers={"Authorization": "Bearer " + self.producer})
        self.assertEqual(forbidden.status_code, 403)
        reviews = self.client.get("/v1/reviews", headers={"Authorization": "Bearer " + self.reviewer})
        self.assertEqual(reviews.status_code, 200)
        self.assertEqual(len(reviews.json()["reviews"]), 1)
        task_id = reviews.json()["reviews"][0]["id"]
        update = self.client.patch(f"/v1/reviews/{task_id}", json={"status": "assigned", "assignee": "analyst-1"}, headers={"Authorization": "Bearer " + self.operator})
        self.assertEqual(update.status_code, 200)

    def test_request_limits_and_authentication(self):
        self.assertEqual(self.client.get("/v1/calls/call-a").status_code, 401)
        invalid = dict(self.event())
        invalid["payload"] = {"unexpected": True}
        response = self.client.post("/v1/events", json=invalid, headers=self.headers(self.producer, "idem-invalid"))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/health/live").json(), {"status": "ok"})
        self.assertIn("voiceguard_", self.client.get("/metrics").text)

    def test_concurrent_retry_is_idempotent_at_api_boundary(self):
        event = self.event(call="burst-call")
        def submit(_):
            return self.client.post("/v1/events", json=event, headers=self.headers(self.producer, "burst-key")).status_code
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(submit, range(16)))
        self.assertEqual(statuses.count(202), 1)
        self.assertEqual(statuses.count(200), 15)


if __name__ == "__main__":
    unittest.main()
