# VoiceGuard production operations

This runbook describes the production-oriented profile. It is not a claim that the current workstation has a production deployment.

## Service boundaries

The API accepts authenticated, tenant-scoped structured events and writes them to PostgreSQL. The worker claims a database-backed audit job lease, replays the immutable event history with the pinned policy/model, writes a new audit revision and completes the job. A worker crash leaves the lease to expire; the next claim explicitly reclaims expired `processing` leases, and a retry is idempotent at the event and review-task uniqueness constraints. A poison job moves to `dead_letter` after the configured attempt limit and remains visible for operator action.

## Health and metrics

- `/health/live` checks process liveness only.
- `/health/ready` checks the configured persistence adapter.
- `/metrics` exposes dependency-free counters suitable for scraping.
- Logs are JSON-safe application messages and do not include raw event text, bearer tokens or query strings.

For a real deployment, add OpenTelemetry traces, database pool metrics, queue age/depth, model-worker restart counts, review SLA age and alert routing. Do not use tenant IDs, call IDs or transcript text as unbounded metric labels.

## Retention and privacy

The application does not choose a universal retention period. The operator must set a tenant- and jurisdiction-specific policy before ingesting real transcripts. Keep raw transcripts only for the shortest approved period, retain redacted findings and immutable audit metadata for the approved audit period, and implement authenticated deletion/export workflows. Encryption in transit, encryption at rest, secret rotation and least-privilege database credentials are deployment requirements.

The built-in redactor is a defense-in-depth measure for common OTP, card, ID, password and bearer-token patterns. It is not a complete detector of sensitive information; do not rely on it as a legal or privacy guarantee.

## Backup and restore

Use managed PostgreSQL point-in-time recovery or encrypted backups. At minimum:

1. Back up `calls`, `events`, `review_tasks`, `audit_jobs` and the Alembic version table using an encrypted, access-controlled destination.
2. Record the policy version, model ID and model/config hashes used by the restored audit revisions.
3. Restore into an isolated database and run `alembic upgrade head` before allowing writes.
4. Run idempotency, tenant-isolation, queue-retry and report-replay checks against the restored copy.
5. Record the restore timestamp, backup identifier and verification result in the operational change log.

Backups may contain sensitive transcripts and require the same access controls as the primary database.

## Failure response

- Database unavailable: readiness fails and the API returns `503` without acknowledging the event.
- Duplicate event: the durable event key returns `duplicate`; no second event or logical finding is created.
- Conflicting event: return `409`, taint the call and create review work.
- Missing sequence or end marker: retain `incomplete`/review state; do not clear the call.
- Model timeout or invalid output: terminate/recycle the isolated worker where configured and retain review-required status.
- Queue backlog: throttle producers, inspect lease age and move poison jobs to manual review; do not drop accepted events.

Before production use, run a scheduled restore drill and failure-injection test against a non-production copy. The repository currently contains the code paths and local tests, but a live PostgreSQL/Docker drill has not been completed on the development workstation.
