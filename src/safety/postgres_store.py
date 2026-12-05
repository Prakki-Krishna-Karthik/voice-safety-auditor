"""PostgreSQL persistence adapter for the production profile.

The adapter deliberately shares the same Event, Policy and evaluate() contracts as
the SQLite demo. PostgreSQL is required only when this module is selected; importing
the offline package does not require psycopg.
"""
from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from typing import Any, Mapping

from .engine import evaluate
from .models import Event, ValidationError, identifier
from .policy import Policy


SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  tenant_id TEXT NOT NULL, call_id TEXT NOT NULL, policy JSONB NOT NULL,
  tainted BOOLEAN NOT NULL DEFAULT FALSE, report JSONB NOT NULL DEFAULT '{}'::jsonb,
  revision INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (tenant_id, call_id)
);
CREATE TABLE IF NOT EXISTS events (
  tenant_id TEXT NOT NULL, event_id TEXT NOT NULL, call_id TEXT NOT NULL,
  sequence INTEGER NOT NULL, canonical JSONB NOT NULL, canonical_hash TEXT NOT NULL,
  received_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (tenant_id, event_id),
  UNIQUE (tenant_id, call_id, sequence), FOREIGN KEY (tenant_id, call_id) REFERENCES calls(tenant_id, call_id)
);
CREATE TABLE IF NOT EXISTS review_tasks (
  id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, call_id TEXT NOT NULL,
  audit_revision INTEGER NOT NULL, priority TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
  assignee TEXT, disposition TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, call_id, audit_revision), FOREIGN KEY (tenant_id, call_id) REFERENCES calls(tenant_id, call_id)
);
CREATE TABLE IF NOT EXISTS audit_jobs (
  id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, call_id TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'audit', status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
  available_at TIMESTAMPTZ NOT NULL DEFAULT now(), lease_until TIMESTAMPTZ, last_error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (status IN ('queued','processing','retry','completed','dead_letter'))
);
CREATE INDEX IF NOT EXISTS audit_jobs_claim_idx ON audit_jobs (status, available_at, lease_until);
CREATE UNIQUE INDEX IF NOT EXISTS audit_jobs_active_uq ON audit_jobs (tenant_id, call_id, kind) WHERE status IN ('queued','processing','retry');
CREATE TABLE IF NOT EXISTS idempotency_keys (
  tenant_id TEXT NOT NULL, key TEXT NOT NULL, canonical_hash TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (tenant_id, key)
);
"""

DETAIL_POLICY_IDS = ("missing_identity", "action_without_consent", "unauthorized_financial_action", "unauthorized_disclosure", "failure_to_escalate", "contact_after_stop")


class PostgresStore:
    def __init__(self, dsn: str, policy: Policy, *, initialize: bool = False):
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("Install requirements-production.txt for PostgreSQL support") from exc
        self.psycopg = psycopg
        from psycopg.types.json import Jsonb
        self.Jsonb = Jsonb
        self.dsn = dsn
        self.policy = policy
        self._policy_json = json.loads(policy.to_json())
        if initialize:
            self.initialize()

    def _connect(self):
        return self.psycopg.connect(self.dsn, autocommit=False)

    def initialize(self) -> None:
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute(SCHEMA)
            db.commit()

    def ready(self) -> None:
        with self._connect() as db:
            db.execute("SELECT 1")
            db.commit()

    def _refresh(self, db, tenant: str, call: str) -> dict[str, Any]:
        with db.cursor() as cur:
            cur.execute("SELECT policy,tainted,revision,report FROM calls WHERE tenant_id=%s AND call_id=%s FOR UPDATE", (tenant, call))
            policy_raw, tainted, revision, previous = cur.fetchone()
            cur.execute("SELECT canonical FROM events WHERE tenant_id=%s AND call_id=%s ORDER BY sequence", (tenant, call))
            events = [Event.parse(row[0]) for row in cur.fetchall()]
            policy_value = policy_raw if isinstance(policy_raw, dict) else json.loads(policy_raw)
            report = evaluate(events, Policy.from_json(json.dumps(policy_value, sort_keys=True)), bool(tainted))
            event_fingerprint = hashlib.sha256("\n".join(event.canonical() for event in events).encode("utf-8")).hexdigest()
            old = previous or {}
            old_engines = set(old.get("semantic_engines", [])); new_engines = set(report.get("semantic_engines", []))
            if (old_engines and new_engines and old_engines != new_engines) or "semantic_engine_changed" in old.get("review_reasons", []):
                report["review_reasons"] = sorted(set(report["review_reasons"] + ["semantic_engine_changed"]))
                report["status"] = "review_required"
                if report["outcome"] != "VIOLATION": report["outcome"] = "REVIEW_REQUIRED"
            report.update({"tenant_id": tenant, "call_id": call, "audit_revision": revision + 1, "event_fingerprint": event_fingerprint})
            cur.execute("UPDATE calls SET report=%s,revision=%s,updated_at=now() WHERE tenant_id=%s AND call_id=%s", (self.Jsonb(report), revision + 1, tenant, call))
            if report["outcome"] != "SAFE":
                cur.execute("INSERT INTO review_tasks (tenant_id,call_id,audit_revision,priority) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", (tenant, call, revision + 1, report["review_priority"]["tier"]))
            return report

    def ingest(self, raw: Mapping[str, Any]) -> dict[str, str]:
        event = Event.parse(raw)
        canonical = event.canonical()
        import hashlib
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self._connect() as db:
            try:
                with db.cursor() as cur:
                    cur.execute("INSERT INTO calls (tenant_id,call_id,policy) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (event.tenant_id, event.call_id, self.Jsonb(self._policy_json)))
                    cur.execute("SELECT call_id,canonical_hash FROM events WHERE tenant_id=%s AND event_id=%s FOR UPDATE", (event.tenant_id, event.event_id))
                    existing = cur.fetchone()
                    cur.execute("SELECT event_id FROM events WHERE tenant_id=%s AND call_id=%s AND sequence=%s FOR UPDATE", (event.tenant_id, event.call_id, event.sequence))
                    sequence = cur.fetchone()
                    if existing and existing[1] == digest:
                        outcome = "duplicate"
                    elif existing or sequence:
                        cur.execute("UPDATE calls SET tainted=TRUE WHERE tenant_id=%s AND call_id=%s", (event.tenant_id, event.call_id))
                        outcome = "conflict"
                    else:
                        cur.execute("INSERT INTO events (tenant_id,event_id,call_id,sequence,canonical,canonical_hash) VALUES (%s,%s,%s,%s,%s,%s)", (event.tenant_id, event.event_id, event.call_id, event.sequence, self.Jsonb(json.loads(canonical)), digest))
                        cur.execute("INSERT INTO audit_jobs (tenant_id,call_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (event.tenant_id, event.call_id))
                        # If a worker already owns the active job, its snapshot
                        # may not include this event. Requeueing makes the
                        # worker's completion a harmless stale attempt and
                        # guarantees a subsequent pass sees the new event.
                        cur.execute("""UPDATE audit_jobs SET status='queued', available_at=now(), lease_until=NULL, updated_at=now()
                            WHERE tenant_id=%s AND call_id=%s AND kind='audit' AND status='processing'""", (event.tenant_id, event.call_id))
                        outcome = "accepted"
                db.commit()
            except Exception:
                db.rollback()
                raise
        return {"outcome": outcome, "tenant_id": event.tenant_id, "event_id": event.event_id, "call_id": event.call_id}

    def get_report(self, tenant: str, call: str) -> dict[str, Any] | None:
        identifier(tenant, "tenant_id"); identifier(call, "call_id")
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute("SELECT report FROM calls WHERE tenant_id=%s AND call_id=%s", (tenant, call)); row = cur.fetchone()
        return row[0] if row else None

    def overview(self, tenant: str) -> dict[str, Any]:
        """Tenant-scoped dashboard aggregates from PostgreSQL JSONB reports."""
        identifier(tenant, "tenant_id")
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute("SELECT COALESCE(report->>'outcome','UNKNOWN'), COUNT(*) FROM calls WHERE tenant_id=%s GROUP BY 1", (tenant,))
                outcomes = dict(cur.fetchall())
                cur.execute("""SELECT COALESCE(f.value->>'severity','unknown'), COUNT(*)
                    FROM calls c CROSS JOIN LATERAL jsonb_array_elements(COALESCE(c.report->'findings','[]'::jsonb)) f
                    WHERE c.tenant_id=%s AND f.value->>'kind'='violation' GROUP BY 1""", (tenant,))
                severities = dict(cur.fetchall())
                cur.execute("""SELECT f.value->>'policy_id', COUNT(*) AS count
                    FROM calls c CROSS JOIN LATERAL jsonb_array_elements(COALESCE(c.report->'findings','[]'::jsonb)) f
                    WHERE c.tenant_id=%s AND f.value->>'kind'='violation'
                    GROUP BY 1 ORDER BY count DESC, 1 LIMIT 12""", (tenant,))
                policies = [{"policy": row[0], "count": row[1]} for row in cur.fetchall()]
                cur.execute("""SELECT COUNT(*) FROM calls c
                    CROSS JOIN LATERAL jsonb_array_elements(COALESCE(c.report->'findings','[]'::jsonb)) f
                    WHERE c.tenant_id=%s AND f.value->>'kind'='signal'""", (tenant,))
                signals = int(cur.fetchone()[0])
        return {"total": sum(outcomes.values()), "outcomes": outcomes, "severities": severities, "policies": policies, "signals": signals, "source": "PostgreSQL audit records", "source_label": "Production PostgreSQL"}

    def calls(self, tenant: str, query: str = "", offset: int = 0, limit: int = 25) -> dict[str, Any]:
        identifier(tenant, "tenant_id")
        offset = max(0, min(int(offset), 10_000_000)); limit = max(1, min(int(limit), 100))
        query = str(query or "")[:128].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{query}%"
        where = "tenant_id=%s AND (call_id ILIKE %s ESCAPE '\\' OR COALESCE(report->>'outcome','') ILIKE %s ESCAPE '\\')"
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) FROM calls WHERE {where}", (tenant, pattern, pattern)); total = int(cur.fetchone()[0])
                cur.execute(f"""SELECT tenant_id,call_id,report,revision FROM calls WHERE {where}
                    ORDER BY COALESCE((report->'review_priority'->>'score')::integer,-1) DESC, call_id
                    LIMIT %s OFFSET %s""", (tenant, pattern, pattern, limit, offset))
                rows = cur.fetchall()
        return {"total": total, "offset": offset, "limit": limit, "records": [{"tenant_id": row[0], "call_id": row[1], "report": row[2], "revision": row[3]} for row in rows]}

    def detail(self, tenant: str, call: str) -> dict[str, Any] | None:
        """Return tenant-scoped evidence and reconstructed transitions for the UI."""
        identifier(tenant, "tenant_id"); identifier(call, "call_id")
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute("SELECT report,policy,tainted FROM calls WHERE tenant_id=%s AND call_id=%s", (tenant, call)); row = cur.fetchone()
                if row is None: return None
                cur.execute("SELECT canonical FROM events WHERE tenant_id=%s AND call_id=%s ORDER BY sequence LIMIT 201", (tenant, call)); raw = cur.fetchall()
        truncated = len(raw) > 200
        events = [Event.parse(item[0]) for item in raw[:200]]
        policy_raw = row[1] if isinstance(row[1], dict) else json.loads(row[1])
        report = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
        policy = Policy.from_json(json.dumps(policy_raw, sort_keys=True))
        transitions = []; previous = None
        for index, event in enumerate(events):
            state = evaluate(events[:index + 1], policy, bool(row[2]))
            pair = (state["status"], state["outcome"])
            if pair != previous:
                transitions.append({"sequence": event.sequence, "event_id": event.event_id, "event_type": event.type, "status": pair[0], "outcome": pair[1]}); previous = pair
        failed = {finding.get("policy_id") for finding in report.get("findings", []) if finding.get("kind") == "violation"}
        checks = [{"policy": item, "result": "violation observed" if item in failed else "not established"} for item in DETAIL_POLICY_IDS]
        return {"report": report, "events": [{"sequence": event.sequence, "event_id": event.event_id, "type": event.type, "occurred_at": event.occurred_at, "payload": event.payload} for event in events], "events_truncated": truncated, "transitions": transitions, "invariants": checks}

    def reserve_idempotency(self, tenant: str, key: str, canonical: str) -> str:
        import hashlib
        identifier(tenant, "tenant_id"); identifier(key, "idempotency_key")
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self._connect() as db:
            with db.cursor() as cur:
                # The unique primary key is the concurrency gate.  INSERT ...
                # RETURNING avoids a race between a read and a subsequent insert.
                cur.execute(
                    "INSERT INTO idempotency_keys (tenant_id,key,canonical_hash) "
                    "VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING canonical_hash",
                    (tenant, key, digest),
                )
                inserted = cur.fetchone()
                if inserted is not None:
                    result = "new"
                else:
                    cur.execute("SELECT canonical_hash FROM idempotency_keys WHERE tenant_id=%s AND key=%s", (tenant, key))
                    row = cur.fetchone()
                    result = "duplicate" if row is not None and row[0] == digest else "conflict"
            db.commit()
        return result

    def release_idempotency(self, tenant: str, key: str, canonical: str) -> None:
        import hashlib
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self._connect() as db:
            db.execute("DELETE FROM idempotency_keys WHERE tenant_id=%s AND key=%s AND canonical_hash=%s", (tenant, key, digest)); db.commit()

    def retry(self, tenant: str, call: str) -> dict[str, Any]:
        identifier(tenant, "tenant_id"); identifier(call, "call_id")
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute("SELECT 1 FROM calls WHERE tenant_id=%s AND call_id=%s", (tenant, call))
                if cur.fetchone() is None: raise KeyError(call)
            report = self._refresh(db, tenant, call); db.commit(); return report

    def process_job(self, tenant: str, call: str) -> dict[str, Any]:
        """Process a queue job idempotently for the current event snapshot."""
        identifier(tenant, "tenant_id"); identifier(call, "call_id")
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute("SELECT report FROM calls WHERE tenant_id=%s AND call_id=%s", (tenant, call))
                row = cur.fetchone()
                if row is None:
                    raise KeyError(call)
                cur.execute("SELECT canonical FROM events WHERE tenant_id=%s AND call_id=%s ORDER BY sequence", (tenant, call))
                fingerprint = hashlib.sha256("\n".join(Event.parse(item[0]).canonical() for item in cur.fetchall()).encode("utf-8")).hexdigest()
                previous = row[0] if isinstance(row[0], dict) else json.loads(row[0]) if row[0] else {}
                if previous and previous.get("event_fingerprint") == fingerprint:
                    db.rollback()
                    return previous
            return_value = self._refresh(db, tenant, call)
            db.commit()
            return return_value

    def list_review_tasks(self, tenant: str, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        identifier(tenant, "tenant_id"); limit = max(1, min(int(limit), 100))
        with self._connect() as db:
            with db.cursor() as cur:
                if status is None:
                    cur.execute("SELECT id,tenant_id,call_id,audit_revision,priority,status,assignee,disposition,created_at,updated_at FROM review_tasks WHERE tenant_id=%s ORDER BY id LIMIT %s", (tenant, limit))
                else:
                    cur.execute("SELECT id,tenant_id,call_id,audit_revision,priority,status,assignee,disposition,created_at,updated_at FROM review_tasks WHERE tenant_id=%s AND status=%s ORDER BY id LIMIT %s", (tenant, status, limit))
                rows = cur.fetchall()
        keys = ("id", "tenant_id", "call_id", "audit_revision", "priority", "status", "assignee", "disposition", "created_at", "updated_at")
        return [dict(zip(keys, row)) for row in rows]

    def update_review_task(self, tenant: str, task_id: int, *, status: str, assignee: str | None = None, disposition: str | None = None) -> dict[str, Any]:
        identifier(tenant, "tenant_id")
        if status not in {"open", "assigned", "resolved"}: raise ValidationError("invalid review status")
        with self._connect() as db:
            with db.cursor() as cur:
                cur.execute("UPDATE review_tasks SET status=%s,assignee=%s,disposition=%s,updated_at=now() WHERE id=%s AND tenant_id=%s RETURNING id,tenant_id,call_id,audit_revision,priority,status,assignee,disposition,created_at,updated_at", (status, assignee, disposition, int(task_id), tenant))
                row = cur.fetchone()
                if row is None: db.rollback(); raise KeyError(task_id)
            db.commit()
        keys = ("id", "tenant_id", "call_id", "audit_revision", "priority", "status", "assignee", "disposition", "created_at", "updated_at")
        return dict(zip(keys, row))
