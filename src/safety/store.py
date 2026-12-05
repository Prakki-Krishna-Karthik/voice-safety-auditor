from __future__ import annotations

import json
import logging
import sqlite3
import os
import threading
from datetime import datetime, timezone
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Mapping

from .engine import evaluate
from .models import Event, ValidationError, identifier
from .policy import Policy

logger = logging.getLogger("safety.audit")


@lru_cache(maxsize=128)
def _parse_policy(snapshot: str) -> Policy:
    """Immutable policy snapshots can be reused safely across calls and threads."""
    return Policy.from_json(snapshot)


class AuditStore:
    """SQLite-backed ingestion. Each write serializes under one transaction.

    Suitable for a single local instance; not a distributed queue or PostgreSQL substitute.
    """

    def __init__(self, path: str | Path, policy: Policy, *, reuse_connections: bool | None = None):
        self.path = str(path)
        if self.path == ":memory:":
            raise ValueError("use a file database for independent worker connections")
        self.policy = policy
        self._policy_json = policy.to_json()
        self._reuse_connections = os.getenv("VOICEGUARD_SQLITE_REUSE_CONNECTIONS") == "1" if reuse_connections is None else reuse_connections
        self._local = threading.local()
        with self._connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS calls (
                  tenant_id TEXT NOT NULL, call_id TEXT NOT NULL, policy TEXT NOT NULL,
                  tainted INTEGER NOT NULL DEFAULT 0, report TEXT NOT NULL DEFAULT '{}',
                  revision INTEGER NOT NULL DEFAULT 0,
                  PRIMARY KEY (tenant_id, call_id));
                CREATE TABLE IF NOT EXISTS events (
                  tenant_id TEXT NOT NULL, event_id TEXT NOT NULL, call_id TEXT NOT NULL,
                  sequence INTEGER NOT NULL, canonical TEXT NOT NULL,
                  PRIMARY KEY (tenant_id, event_id),
                  UNIQUE (tenant_id, call_id, sequence),
                  FOREIGN KEY (tenant_id, call_id) REFERENCES calls(tenant_id, call_id));
                CREATE TABLE IF NOT EXISTS review_tasks (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  tenant_id TEXT NOT NULL,
                  call_id TEXT NOT NULL,
                  audit_revision INTEGER NOT NULL,
                  priority TEXT NOT NULL,
                  status TEXT NOT NULL DEFAULT 'open',
                  assignee TEXT,
                  disposition TEXT,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL,
                  UNIQUE (tenant_id, call_id, audit_revision),
                  FOREIGN KEY (tenant_id, call_id) REFERENCES calls(tenant_id, call_id));
                CREATE TABLE IF NOT EXISTS idempotency_keys (
                  tenant_id TEXT NOT NULL,
                  key TEXT NOT NULL,
                  canonical TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  PRIMARY KEY (tenant_id, key));
            """)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._reuse_connections:
            db = getattr(self._local, "connection", None)
            if db is None:
                db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA busy_timeout=30000")
                self._local.connection = db
            try:
                yield db
            except BaseException:
                if db.in_transaction:
                    db.rollback()
                raise
            return
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA busy_timeout=30000")
            yield db
        finally:
            db.close()

    def _ensure_call(self, db: sqlite3.Connection, tenant: str, call: str) -> None:
        db.execute("INSERT OR IGNORE INTO calls (tenant_id, call_id, policy) VALUES (?, ?, ?)", (tenant, call, self._policy_json))

    def _refresh(self, db: sqlite3.Connection, tenant: str, call: str) -> None:
        policy_raw, tainted, revision, previous_raw = db.execute("SELECT policy, tainted, revision, report FROM calls WHERE tenant_id=? AND call_id=?", (tenant, call)).fetchone()
        rows = db.execute("SELECT canonical FROM events WHERE tenant_id=? AND call_id=? ORDER BY sequence", (tenant, call)).fetchall()
        events = [Event.parse(json.loads(row[0])) for row in rows]
        report = evaluate(events, _parse_policy(policy_raw), bool(tainted))
        previous=json.loads(previous_raw)
        old_engines=set(previous.get("semantic_engines",[]));new_engines=set(report.get("semantic_engines",[]))
        if (old_engines and new_engines and old_engines!=new_engines) or "semantic_engine_changed" in previous.get("review_reasons",[]):
            report["review_reasons"]=sorted(set(report["review_reasons"]+["semantic_engine_changed"]))
            report["status"]="review_required"
            if report["outcome"]!="VIOLATION":report["outcome"]="REVIEW_REQUIRED"
            if report["review_priority"]["tier"]=="NONE":report["review_priority"]["tier"]="P2"
        report.update({"tenant_id": tenant, "call_id": call, "audit_revision": revision + 1})
        db.execute("UPDATE calls SET report=?, revision=? WHERE tenant_id=? AND call_id=?", (json.dumps(report, sort_keys=True), revision + 1, tenant, call))
        if report["outcome"] != "SAFE":
            now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            db.execute("""INSERT OR IGNORE INTO review_tasks
                (tenant_id, call_id, audit_revision, priority, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)""", (tenant, call, revision + 1, report["review_priority"]["tier"], now, now))

    def _taint(self, db: sqlite3.Connection, tenant: str, call: str) -> None:
        self._ensure_call(db, tenant, call)
        db.execute("UPDATE calls SET tainted=1 WHERE tenant_id=? AND call_id=?", (tenant, call))
        self._refresh(db, tenant, call)

    def ingest(self, raw: Mapping[str, Any]) -> dict[str, str]:
        try:
            event = Event.parse(raw)
        except (ValidationError, TypeError) as exc:
            # An identifiable rejected event taints the call until explicitly resolved.
            if isinstance(raw, dict):
                try:
                    tenant = identifier(raw.get("tenant_id"), "tenant_id")
                    call = identifier(raw.get("call_id"), "call_id")
                except ValidationError:
                    pass
                else:
                    with self._connect() as db:
                        db.execute("BEGIN IMMEDIATE")
                        self._taint(db, tenant, call)
                        db.commit()
            logger.info(json.dumps({"action": "ingest", "outcome": "invalid"}))
            return {"outcome": "invalid", "reason": str(exc)}
        canonical = event.canonical()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._ensure_call(db, event.tenant_id, event.call_id)
            existing = db.execute("SELECT call_id, canonical FROM events WHERE tenant_id=? AND event_id=?", (event.tenant_id, event.event_id)).fetchone()
            sequence = db.execute("SELECT event_id FROM events WHERE tenant_id=? AND call_id=? AND sequence=?", (event.tenant_id, event.call_id, event.sequence)).fetchone()
            if existing and existing[1] == canonical:
                outcome = "duplicate"
            elif existing or sequence:
                self._taint(db, event.tenant_id, event.call_id)
                if existing and existing[0] != event.call_id:
                    self._taint(db, event.tenant_id, existing[0])
                outcome = "conflict"
            else:
                db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?)", (event.tenant_id, event.event_id, event.call_id, event.sequence, canonical))
                self._refresh(db, event.tenant_id, event.call_id)
                outcome = "accepted"
            db.commit()
        logger.info(json.dumps({"action": "ingest", "outcome": outcome}))
        return {"outcome": outcome, "tenant_id": event.tenant_id, "event_id": event.event_id, "call_id": event.call_id}

    def get_report(self, tenant: str, call: str) -> dict[str, Any] | None:
        identifier(tenant, "tenant_id")
        identifier(call, "call_id")
        with self._connect() as db:
            row = db.execute("SELECT report FROM calls WHERE tenant_id=? AND call_id=?", (tenant, call)).fetchone()
        return json.loads(row[0]) if row else None

    def get_event(self, tenant: str, call: str, event_id: str) -> dict[str, Any] | None:
        """Fetch sensitive evidence for a trusted local caller; authorization is external."""
        for value, label in ((tenant, "tenant_id"), (call, "call_id"), (event_id, "event_id")):
            identifier(value, label)
        with self._connect() as db:
            row = db.execute("SELECT canonical FROM events WHERE tenant_id=? AND call_id=? AND event_id=?", (tenant, call, event_id)).fetchone()
        return json.loads(row[0]) if row else None

    def retry(self, tenant: str, call: str) -> dict[str, Any]:
        """Re-evaluate a committed call as a new audit revision."""
        identifier(tenant, "tenant_id")
        identifier(call, "call_id")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM calls WHERE tenant_id=? AND call_id=?", (tenant, call)).fetchone() is None:
                db.rollback()
                raise KeyError(call)
            self._refresh(db, tenant, call)
            db.commit()
            row = db.execute("SELECT report FROM calls WHERE tenant_id=? AND call_id=?", (tenant, call)).fetchone()
        return json.loads(row[0])

    def list_review_tasks(self, tenant: str, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        identifier(tenant, "tenant_id")
        if status is not None and status not in {"open", "assigned", "resolved"}:
            raise ValidationError("invalid review status")
        limit = max(1, min(int(limit), 100))
        with self._connect() as db:
            if status is None:
                rows = db.execute("SELECT id,tenant_id,call_id,audit_revision,priority,status,assignee,disposition,created_at,updated_at FROM review_tasks WHERE tenant_id=? ORDER BY CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 ELSE 2 END, id LIMIT ?", (tenant, limit)).fetchall()
            else:
                rows = db.execute("SELECT id,tenant_id,call_id,audit_revision,priority,status,assignee,disposition,created_at,updated_at FROM review_tasks WHERE tenant_id=? AND status=? ORDER BY id LIMIT ?", (tenant, status, limit)).fetchall()
        keys = ("id", "tenant_id", "call_id", "audit_revision", "priority", "status", "assignee", "disposition", "created_at", "updated_at")
        return [dict(zip(keys, row)) for row in rows]

    def update_review_task(self, tenant: str, task_id: int, *, status: str, assignee: str | None = None, disposition: str | None = None) -> dict[str, Any]:
        identifier(tenant, "tenant_id")
        if status not in {"open", "assigned", "resolved"}:
            raise ValidationError("invalid review status")
        if assignee is not None:
            identifier(assignee, "assignee")
        if disposition is not None and len(disposition) > 2_000:
            raise ValidationError("disposition is too long")
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE review_tasks SET status=?,assignee=?,disposition=?,updated_at=? WHERE id=? AND tenant_id=?", (status, assignee, disposition, now, int(task_id), tenant)).rowcount
            if not changed:
                db.rollback()
                raise KeyError(task_id)
            db.commit()
            row = db.execute("SELECT id,tenant_id,call_id,audit_revision,priority,status,assignee,disposition,created_at,updated_at FROM review_tasks WHERE id=? AND tenant_id=?", (int(task_id), tenant)).fetchone()
        keys = ("id", "tenant_id", "call_id", "audit_revision", "priority", "status", "assignee", "disposition", "created_at", "updated_at")
        return dict(zip(keys, row))

    def ready(self) -> None:
        with self._connect() as db:
            db.execute("SELECT 1").fetchone()

    def reserve_idempotency(self, tenant: str, key: str, canonical: str) -> str:
        identifier(tenant, "tenant_id")
        identifier(key, "idempotency_key")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT canonical FROM idempotency_keys WHERE tenant_id=? AND key=?", (tenant, key)).fetchone()
            if row is None:
                now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                db.execute("INSERT INTO idempotency_keys (tenant_id,key,canonical,created_at) VALUES (?,?,?,?)", (tenant, key, canonical, now))
                result = "new"
            else:
                result = "duplicate" if row[0] == canonical else "conflict"
            db.commit()
        return result

    def release_idempotency(self, tenant: str, key: str, canonical: str) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM idempotency_keys WHERE tenant_id=? AND key=? AND canonical=?", (tenant, key, canonical))
            db.commit()
