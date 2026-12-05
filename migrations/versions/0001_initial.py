"""initial VoiceGuard production schema"""
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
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
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS audit_jobs, review_tasks, events, calls")
