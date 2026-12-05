"""allow completed audit job history while deduplicating active work"""
from alembic import op

revision = "0002_active_job_uniqueness"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE audit_jobs DROP CONSTRAINT IF EXISTS "
        "audit_jobs_tenant_id_call_id_kind_status_key"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS audit_jobs_active_uq "
        "ON audit_jobs (tenant_id, call_id, kind) "
        "WHERE status IN ('queued','processing','retry')"
    )


def downgrade():
    op.execute("DROP INDEX IF EXISTS audit_jobs_active_uq")
    op.execute(
        "ALTER TABLE audit_jobs ADD CONSTRAINT "
        "audit_jobs_tenant_id_call_id_kind_status_key "
        "UNIQUE (tenant_id, call_id, kind, status)"
    )
