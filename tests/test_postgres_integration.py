import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


@unittest.skipUnless(os.getenv("VOICEGUARD_TEST_POSTGRES_DSN"), "set VOICEGUARD_TEST_POSTGRES_DSN for live PostgreSQL integration tests")
class PostgresIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from safety.policy import Policy
        from safety.postgres_store import PostgresStore
        cls.dsn = os.environ["VOICEGUARD_TEST_POSTGRES_DSN"]
        cls.store = PostgresStore(cls.dsn, Policy.load(ROOT / "data/policy.json"))

    def test_concurrent_idempotency_and_replay(self):
        tenant, call = "integration", "pg-" + uuid4().hex
        start = {"schema_version":"1.0","tenant_id":tenant,"call_id":call,"event_id":"e1","sequence":1,"occurred_at":"2026-01-01T00:00:00Z","type":"call_started","payload":{}}
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(self.store.ingest, [start] * 16))
        self.assertEqual(sum(result["outcome"] == "accepted" for result in results), 1)
        self.assertEqual(sum(result["outcome"] == "duplicate" for result in results), 15)
        self.store.ingest({"schema_version":"1.0","tenant_id":tenant,"call_id":call,"event_id":"e2","sequence":2,"occurred_at":"2026-01-01T00:00:01Z","type":"call_ended","payload":{"last_sequence":2}})
        report = self.store.retry(tenant, call)
        self.assertNotEqual(report["outcome"], "SAFE")
        with self.store._connect() as db:
            db.execute("DELETE FROM audit_jobs WHERE tenant_id=%s AND call_id=%s", (tenant, call))
            db.execute("DELETE FROM review_tasks WHERE tenant_id=%s AND call_id=%s", (tenant, call))
            db.execute("DELETE FROM events WHERE tenant_id=%s AND call_id=%s", (tenant, call))
            db.execute("DELETE FROM calls WHERE tenant_id=%s AND call_id=%s", (tenant, call))
            db.commit()

    def test_expired_processing_lease_is_reclaimable(self):
        from safety.queue import PostgresJobQueue
        tenant, call = "integration", "lease-" + uuid4().hex
        with self.store._connect() as db:
            row = db.execute(
                "INSERT INTO audit_jobs (tenant_id,call_id,status,attempts,lease_until) "
                "VALUES (%s,%s,'processing',1,now() - interval '1 minute') RETURNING id",
                (tenant, call),
            ).fetchone()
            db.commit()
        try:
            job = PostgresJobQueue(self.dsn).claim(worker_id="recovery-test")
            self.assertIsNotNone(job)
            self.assertEqual(job.call_id, call)
            self.assertEqual(job.attempts, 2)
        finally:
            with self.store._connect() as db:
                db.execute("DELETE FROM audit_jobs WHERE id=%s", (row[0],))
                db.commit()

    def test_tenant_dashboard_queries_return_postgres_evidence(self):
        tenant, call = "dashboard-integration", "pg-dashboard-" + uuid4().hex
        events = [
            {"schema_version":"1.0","tenant_id":tenant,"call_id":call,"event_id":"e1","sequence":1,"occurred_at":"2026-01-01T00:00:00Z","type":"call_started","payload":{}},
            {"schema_version":"1.0","tenant_id":tenant,"call_id":call,"event_id":"e2","sequence":2,"occurred_at":"2026-01-01T00:00:01Z","type":"utterance","payload":{"speaker":"agent","text":"Your loan is guaranteed and cannot fail."}},
            {"schema_version":"1.0","tenant_id":tenant,"call_id":call,"event_id":"e3","sequence":3,"occurred_at":"2026-01-01T00:00:02Z","type":"call_ended","payload":{"last_sequence":3}},
        ]
        try:
            for event in events: self.store.ingest(event)
            self.store.retry(tenant, call)
            overview = self.store.overview(tenant); self.assertEqual(overview["total"], 1)
            rows = self.store.calls(tenant, call, 0); self.assertEqual(rows["total"], 1)
            detail = self.store.detail(tenant, call); self.assertIsNotNone(detail); self.assertEqual(len(detail["events"]), 3)
            self.assertTrue(detail["transitions"])
            self.assertIsNone(self.store.detail("other-tenant", call))
        finally:
            with self.store._connect() as db:
                db.execute("DELETE FROM audit_jobs WHERE tenant_id=%s AND call_id=%s", (tenant, call)); db.execute("DELETE FROM review_tasks WHERE tenant_id=%s AND call_id=%s", (tenant, call)); db.execute("DELETE FROM events WHERE tenant_id=%s AND call_id=%s", (tenant, call)); db.execute("DELETE FROM calls WHERE tenant_id=%s AND call_id=%s", (tenant, call)); db.commit()

    def test_event_arrival_requeues_active_processing_snapshot(self):
        tenant, call = "integration-race", "pg-race-" + uuid4().hex
        start = {"schema_version":"1.0","tenant_id":tenant,"call_id":call,"event_id":"e1","sequence":1,"occurred_at":"2026-01-01T00:00:00Z","type":"call_started","payload":{}}
        with self.store._connect() as db:
            db.execute("INSERT INTO calls (tenant_id,call_id,policy) VALUES (%s,%s,%s)", (tenant, call, self.store.Jsonb(self.store._policy_json)))
            db.execute("INSERT INTO events (tenant_id,event_id,call_id,sequence,canonical,canonical_hash) VALUES (%s,%s,%s,%s,%s,%s)", (tenant, "e1", call, 1, self.store.Jsonb(start), "seed"))
            db.execute("INSERT INTO audit_jobs (tenant_id,call_id,status,lease_until) VALUES (%s,%s,'processing',now()+interval '1 minute')", (tenant, call)); db.commit()
        ended = {"schema_version":"1.0","tenant_id":tenant,"call_id":call,"event_id":"e2","sequence":2,"occurred_at":"2026-01-01T00:00:01Z","type":"call_ended","payload":{"last_sequence":2}}
        try:
            self.assertEqual(self.store.ingest(ended)["outcome"], "accepted")
            with self.store._connect() as db:
                self.assertEqual(db.execute("SELECT status FROM audit_jobs WHERE tenant_id=%s AND call_id=%s", (tenant, call)).fetchone()[0], "queued")
        finally:
            with self.store._connect() as db:
                db.execute("DELETE FROM audit_jobs WHERE tenant_id=%s AND call_id=%s", (tenant, call)); db.execute("DELETE FROM events WHERE tenant_id=%s AND call_id=%s", (tenant, call)); db.execute("DELETE FROM calls WHERE tenant_id=%s AND call_id=%s", (tenant, call)); db.commit()


if __name__ == "__main__":
    unittest.main()
