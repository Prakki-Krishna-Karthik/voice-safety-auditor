"""PostgreSQL-backed audit job leases and retry policy."""
from __future__ import annotations

import os
import socket
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


@dataclass(frozen=True)
class Job:
    id: int
    tenant_id: str
    call_id: str
    attempts: int
    lease_until: datetime


class PostgresJobQueue:
    def __init__(self, dsn: str, *, lease_seconds: int = 60, max_attempts: int = 5, base_backoff_seconds: int = 2):
        if lease_seconds <= 0 or max_attempts <= 0 or base_backoff_seconds <= 0:
            raise ValueError("queue limits must be positive")
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("Install requirements-production.txt for PostgreSQL support") from exc
        self.psycopg = psycopg
        self.dsn = dsn
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self.base_backoff_seconds = base_backoff_seconds

    def _connect(self):
        return self.psycopg.connect(self.dsn, autocommit=False)

    def enqueue(self, tenant_id: str, call_id: str) -> None:
        with self._connect() as db:
            db.execute("INSERT INTO audit_jobs (tenant_id,call_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (tenant_id, call_id))
            db.commit()

    def claim(self, *, worker_id: str | None = None) -> Job | None:
        worker = worker_id or f"{socket.gethostname()}:{os.getpid()}"
        lease = datetime.now(timezone.utc) + timedelta(seconds=self.lease_seconds)
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute("""SELECT id,tenant_id,call_id,attempts FROM audit_jobs
                    WHERE available_at <= now()
                      AND (status IN ('queued','retry')
                           OR (status='processing' AND lease_until < now()))
                    ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT 1""")
                row = cur.fetchone()
                if row is None:
                    db.rollback()
                    return None
                cur.execute("""UPDATE audit_jobs SET status='processing', attempts=attempts+1,
                    lease_until=%s, last_error=NULL, updated_at=now()
                    WHERE id=%s""", (lease, row[0]))
            db.commit()
        return Job(int(row[0]), row[1], row[2], int(row[3]) + 1, lease)

    def heartbeat(self, job_id: int) -> None:
        lease = datetime.now(timezone.utc) + timedelta(seconds=self.lease_seconds)
        with self._connect() as db:
            db.execute("UPDATE audit_jobs SET lease_until=%s,updated_at=now() WHERE id=%s AND status='processing'", (lease, int(job_id)))
            db.commit()

    def complete(self, job_id: int) -> None:
        with self._connect() as db:
            db.execute("UPDATE audit_jobs SET status='completed',lease_until=NULL,updated_at=now() WHERE id=%s AND status='processing'", (int(job_id),))
            db.commit()

    def fail(self, job: Job, error: str) -> str:
        safe_error = str(error).replace("\n", " ")[:2_000]
        terminal = job.attempts >= self.max_attempts
        next_status = "dead_letter" if terminal else "retry"
        delay = self.base_backoff_seconds * (2 ** max(0, job.attempts - 1))
        with self._connect() as db:
            db.execute("""UPDATE audit_jobs SET status=%s,lease_until=NULL,last_error=%s,
                available_at=now() + (%s || ' seconds')::interval,updated_at=now()
                WHERE id=%s AND status='processing'""", (next_status, safe_error, str(delay), int(job.id)))
            db.commit()
        return next_status

    def depth(self) -> int:
        with self._connect() as db:
            row = db.execute("SELECT COUNT(*) FROM audit_jobs WHERE status IN ('queued','retry','processing')").fetchone()
        return int(row[0])


def run_once(queue: PostgresJobQueue, store: Any, *, worker_id: str | None = None) -> bool:
    job = queue.claim(worker_id=worker_id)
    if job is None:
        return False
    try:
        processor = getattr(store, "process_job", store.retry)
        processor(job.tenant_id, job.call_id)
        queue.complete(job.id)
    except Exception as exc:
        queue.fail(job, type(exc).__name__ + ": " + str(exc))
    return True
